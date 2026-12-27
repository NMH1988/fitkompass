"""The public demo's download of its published index and the owner's packing of it (T11.56).

No test reaches the network: every download goes through a local opener that serves bytes from
memory, and the packing runs on a fixture index built with fake embeddings.
"""

import hashlib
import io
import logging
import sqlite3
import tarfile
import urllib.error
import urllib.request

import pytest

from scripts import package_index
from src import config
from src.rag import fetch, store
from src.rag.sources import CHANGES_MADE
from tests.fakes import CHUNKS, build_fixture_index, patch_config

FIXTURE_SOURCES = {"1", "2", "3", "4"}


class LocalResponse(io.BytesIO):
    """A response that serves bytes from memory, as if from this final URL."""

    def __init__(self, data: bytes, url: str) -> None:
        """Keep the bytes and the final URL."""
        super().__init__(data)
        self._url = url

    def geturl(self) -> str:
        """Return the URL the response came from after any redirect."""
        return self._url


class LocalOpener:
    """An opener that records each request and serves the given bytes, or raises an error."""

    def __init__(self, data: bytes = b"", *, url: str | None = None, error=None) -> None:
        """Keep what to serve, the final URL to report and an error to raise."""
        self.data = data
        self.url = url or config.PUBLIC_INDEX_URL
        self.error = error
        self.requests: list[urllib.request.Request] = []

    def open(self, request, *, timeout):
        """Record the request and serve the bytes (or raise the error)."""
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return LocalResponse(self.data, self.url)


# The repo's own credits file, which every package must carry unchanged.
ATTRIBUTION = config.PROJECT_ROOT / "ATTRIBUTION.md"


def _tar(members: list[tuple[tarfile.TarInfo, bytes | None]]) -> bytes:
    """Return a .tar.gz holding these members, each with its bytes (None for no content)."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for info, data in members:
            if data is not None:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            else:
                tar.addfile(info)
    return buffer.getvalue()


def _file(name: str, data: bytes = b"x") -> tuple[tarfile.TarInfo, bytes]:
    """Return a plain file member."""
    return tarfile.TarInfo(name), data


def _publish(monkeypatch, data: bytes) -> None:
    """Make data the published package: its SHA-256 is the one the app checks."""
    monkeypatch.setattr(config, "PUBLIC_INDEX_SHA256", hashlib.sha256(data).hexdigest())


def _unavailable(target, opener) -> None:
    """Assert the download fails as 'unavailable' and leaves no index at target."""
    with pytest.raises(store.IndexNotReadyError) as raised:
        fetch.ensure_index(target, opener=opener)
    assert raised.value.code == "index.unavailable"
    assert not store.index_file_exists(target)


def _statuses(caplog) -> list[str]:
    """Return the status fields of the index_fetch log records."""
    return [r.status for r in caplog.records if r.getMessage() == "index_fetch"]


@pytest.fixture
def package(tmp_path):
    """Pack a fixture index as the owner's script does; return the package's bytes."""
    source = build_fixture_index(tmp_path / "built")
    out = tmp_path / "release" / "fitkompass-index.tar.gz"
    package_index.package(source, out, FIXTURE_SOURCES, ATTRIBUTION)
    return out.read_bytes()


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/NMH1988/fitkompass/releases/download/demo-index-1/x.tar.gz",
        "https://release-assets.githubusercontent.com/github-production-release-asset/1?sig=abc",
        "https://objects.githubusercontent.com/github-production-release-asset-2e65be/1",
    ],
)
def test_github_hosts_over_https_are_allowed(url):
    """The release URL and GitHub's file hosts pass the check."""
    assert fetch.allowed_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/NMH1988/fitkompass/releases/download/demo-index-1/x.tar.gz",
        "https://github.com.example.org/x.tar.gz",
        "https://example.org/x.tar.gz",
        "https://github.com:8443/x.tar.gz",
        "https://user@github.com/x.tar.gz",
        "https://user:pass@github.com/x.tar.gz",
        "https://github.com:bad/x.tar.gz",
        "file:///etc/passwd",
        "",
    ],
)
def test_other_urls_are_refused(url):
    """Plain http, another host, a port, a user name or another scheme fail the check."""
    assert not fetch.allowed_url(url)


def test_the_configured_url_is_allowed_and_a_hash_is_set():
    """The committed URL passes the check and the committed hash is a SHA-256."""
    assert fetch.allowed_url(config.PUBLIC_INDEX_URL)
    assert len(config.PUBLIC_INDEX_SHA256) == 64
    int(config.PUBLIC_INDEX_SHA256, 16)


def test_a_redirect_off_the_allowed_hosts_is_refused():
    """urllib's redirect step refuses a new URL outside GitHub's hosts."""
    handler = fetch._CheckedRedirects()
    request = urllib.request.Request(config.PUBLIC_INDEX_URL)
    with pytest.raises(fetch._FetchError):
        handler.redirect_request(request, None, 302, "Found", {}, "https://example.org/x")


def test_the_published_package_unpacks_into_a_working_index(tmp_path, monkeypatch, caplog, package):
    """The owner's package, with its hash, unpacks into an index that opens with every chunk."""
    _publish(monkeypatch, package)
    opener = LocalOpener(package)
    target = tmp_path / "chroma"
    with caplog.at_level(logging.INFO, logger="src"):
        fetch.ensure_index(target, opener=opener)
    assert store.check_index(target) == len(CHUNKS)
    assert [r.full_url for r in opener.requests] == [config.PUBLIC_INDEX_URL]
    assert _statuses(caplog) == ["unpacked"]
    assert config.PUBLIC_INDEX_URL not in caplog.text
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".index-")]


def test_an_index_already_there_is_not_downloaded(tmp_path):
    """With the database file in place, the opener is never called."""
    target = build_fixture_index(tmp_path / "chroma")
    opener = LocalOpener(error=AssertionError("no download expected"))
    fetch.ensure_index(target, opener=opener)
    assert opener.requests == []


def test_without_a_published_hash_nothing_is_downloaded(tmp_path, monkeypatch, caplog):
    """An empty hash means the package was never published: no request is made."""
    monkeypatch.setattr(config, "PUBLIC_INDEX_SHA256", "")
    opener = LocalOpener(b"anything")
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", opener)
    assert opener.requests == []
    assert _statuses(caplog) == ["not_published"]


def test_a_file_with_another_hash_is_never_unpacked(tmp_path, monkeypatch, caplog, package):
    """A changed or swapped file fails the SHA-256 check and leaves nothing behind."""
    _publish(monkeypatch, package)
    site = tmp_path / "site"
    site.mkdir()
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(site / "chroma", LocalOpener(package + b"tampered"))
    assert _statuses(caplog) == ["hash_mismatch"]
    assert list(site.iterdir()) == []


def test_a_download_above_the_cap_is_refused(tmp_path, monkeypatch, caplog, package):
    """A file larger than the cap is refused while it streams."""
    _publish(monkeypatch, package)
    monkeypatch.setattr(config, "PUBLIC_INDEX_MAX_BYTES", len(package) - 1)
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", LocalOpener(package))
    assert _statuses(caplog) == ["too_large"]


def test_a_response_from_another_host_is_refused(tmp_path, monkeypatch, caplog, package):
    """A response whose final URL left the allowed hosts is refused before it is read."""
    _publish(monkeypatch, package)
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", LocalOpener(package, url="https://example.org/x"))
    assert _statuses(caplog) == ["redirect_refused"]


def test_a_network_error_reads_as_unavailable_and_logs_no_text(tmp_path, caplog):
    """A failed connection is 'unavailable'; its log line holds a diagnostic, never its text."""
    opener = LocalOpener(error=urllib.error.URLError("secret-host-detail"))
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", opener)
    assert _statuses(caplog) == ["failed"]
    assert "secret-host-detail" not in caplog.text
    assert config.PUBLIC_INDEX_URL not in caplog.text


@pytest.mark.parametrize(
    "members",
    [
        [_file("chroma.sqlite3"), _file("../outside.txt")],
        [_file("chroma.sqlite3"), _file("/abs/outside.txt")],
    ],
    ids=["parent", "absolute"],
)
def test_a_member_outside_the_folder_is_refused(tmp_path, monkeypatch, caplog, members):
    """A path that leaves the index's folder is refused, and nothing lands outside it."""
    data = _tar(members)
    _publish(monkeypatch, data)
    work = tmp_path / "work"
    work.mkdir()
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(work / "chroma", LocalOpener(data))
    assert _statuses(caplog) == ["bad_member"]
    assert not (tmp_path / "outside.txt").exists()
    assert list(work.iterdir()) == []


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE])
def test_a_link_or_device_member_is_refused(tmp_path, monkeypatch, caplog, kind):
    """Only plain files and folders are unpacked: a link or a special file fails it all."""
    link = tarfile.TarInfo("chroma.sqlite3")
    link.type = kind
    link.linkname = "/etc/passwd"
    data = _tar([(link, None)])
    _publish(monkeypatch, data)
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", LocalOpener(data))
    assert _statuses(caplog) == ["bad_member"]


def test_an_unpacked_size_above_the_cap_is_refused(tmp_path, monkeypatch, caplog):
    """Members whose sizes add up above the cap are refused before any is written."""
    data = _tar([_file("chroma.sqlite3", b"x" * 64), _file("seg/data.bin", b"y" * 64)])
    _publish(monkeypatch, data)
    monkeypatch.setattr(config, "PUBLIC_INDEX_MAX_UNPACKED_BYTES", 100)
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", LocalOpener(data))
    assert _statuses(caplog) == ["too_large"]


def test_an_archive_without_the_database_is_refused(tmp_path, monkeypatch, caplog):
    """A package with no chroma.sqlite3 is not moved into place."""
    data = _tar([_file("seg/data.bin")])
    _publish(monkeypatch, data)
    with caplog.at_level(logging.INFO, logger="src"):
        _unavailable(tmp_path / "chroma", LocalOpener(data))
    assert _statuses(caplog) == ["no_index_file"]


def test_a_folder_with_other_files_is_never_unpacked_over(tmp_path, monkeypatch, caplog, package):
    """A non-empty folder without an index is left as it is and nothing is downloaded."""
    _publish(monkeypatch, package)
    target = tmp_path / "chroma"
    target.mkdir()
    (target / "notes.txt").write_text("keep", encoding="utf-8")
    opener = LocalOpener(package)
    with caplog.at_level(logging.INFO, logger="src"):
        with pytest.raises(store.IndexNotReadyError):
            fetch.ensure_index(target, opener=opener)
    assert opener.requests == []
    assert (target / "notes.txt").read_text(encoding="utf-8") == "keep"
    assert _statuses(caplog) == ["folder_not_empty"]


def test_an_empty_folder_takes_the_index(tmp_path, monkeypatch, package):
    """An empty folder (e.g. made by the host) is replaced by the unpacked index."""
    _publish(monkeypatch, package)
    target = tmp_path / "chroma"
    target.mkdir()
    fetch.ensure_index(target, opener=LocalOpener(package))
    assert store.check_index(target) == len(CHUNKS)


def test_packing_keeps_the_database_and_its_one_vector_folder(tmp_path, package):
    """The package holds the database, its two notices and the vector folder's plain files."""
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as tar:
        members = tar.getmembers()
    names = [m.name for m in members]
    assert names[:3] == ["chroma.sqlite3", "ATTRIBUTION.md", "NOTICE.md"]
    folders = {name.split("/")[0] for name in names[3:]}
    assert len(folders) == 1
    assert all(m.isfile() or m.isdir() for m in members)
    assert all(m.mtime == 0 and m.uid == 0 and m.uname == "" for m in members)


def test_the_package_carries_the_articles_credits_and_licence_notice(package):
    """Every copy of the chunk text carries ATTRIBUTION.md as committed and the licence notice."""
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as tar:
        attribution = tar.extractfile("ATTRIBUTION.md").read()
        notice = tar.extractfile("NOTICE.md").read().decode("utf-8")
    assert attribution == ATTRIBUTION.read_bytes()
    assert CHANGES_MADE in notice
    assert "ATTRIBUTION.md" in notice
    assert "No endorsement" in notice
    assert "all-rights-reserved notice does not cover" in notice


def test_packing_refuses_without_the_attribution_file(tmp_path):
    """No ATTRIBUTION.md, no package: the chunk text never leaves without its credits."""
    source = build_fixture_index(tmp_path / "built")
    out = tmp_path / "release" / "pkg.tar.gz"
    with pytest.raises(package_index.PackageError):
        package_index.package(source, out, FIXTURE_SOURCES, tmp_path / "missing.md")
    assert not out.exists()


def test_the_unpacked_index_keeps_its_notices(tmp_path, monkeypatch, package):
    """The downloaded index folder holds the credits beside the database."""
    _publish(monkeypatch, package)
    target = tmp_path / "chroma"
    fetch.ensure_index(target, opener=LocalOpener(package))
    assert (target / "ATTRIBUTION.md").read_bytes() == ATTRIBUTION.read_bytes()
    assert (target / "NOTICE.md").is_file()


def test_packing_leaves_no_free_page_in_the_database(tmp_path, package):
    """The published database is compacted: no freed page of an earlier build is left."""
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as tar:
        db = tar.extractfile("chroma.sqlite3").read()
    path = tmp_path / "copy.sqlite3"
    path.write_bytes(db)
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA freelist_count").fetchone()[0] == 0
    finally:
        conn.close()


def test_packing_refuses_a_chunk_of_a_source_not_in_the_manifest(tmp_path):
    """A chunk whose source is not approved stops the packing; no file is written."""
    source = build_fixture_index(tmp_path / "built")
    out = tmp_path / "release" / "pkg.tar.gz"
    with pytest.raises(package_index.PackageError) as raised:
        package_index.package(source, out, {"1", "2", "3"}, ATTRIBUTION)
    assert "4" in str(raised.value)
    assert not out.exists()


def test_packing_refuses_a_missing_index(tmp_path):
    """No index, no package."""
    with pytest.raises(store.IndexNotReadyError):
        package_index.package(
            tmp_path / "none", tmp_path / "pkg.tar.gz", FIXTURE_SOURCES, ATTRIBUTION
        )


class _OneSession:
    """Stands in for the per-session stores: builds a session's client on each call."""

    def client(self, session_id, role, build):
        """Build the client, as a first call in a session does."""
        return build()


@pytest.fixture
def opened(monkeypatch):
    """Record the index download and the index opening instead of doing them."""
    from views import resources

    calls: list[str] = []
    monkeypatch.setattr(fetch, "ensure_index", lambda: calls.append("fetch"))

    def open_index(embeddings=None, persist_dir=None, meter=None):
        """Record the opening and return a stand-in index."""
        calls.append("open")
        return object()

    monkeypatch.setattr(store, "open_index", open_index)
    monkeypatch.setattr(resources, "replay_book", lambda: None)
    monkeypatch.setattr(resources, "visitor_key", lambda: None)
    resources._shared_index.clear()
    yield calls
    resources._shared_index.clear()


def test_the_public_demo_downloads_the_index_before_opening_it(monkeypatch, opened):
    """In the public demo the shared index is downloaded first, then opened."""
    from views import resources

    patch_config(monkeypatch, "public_demo", lambda: True)
    resources.index()
    assert opened == ["fetch", "open"]


def test_a_visitor_key_index_is_downloaded_before_opening_it(monkeypatch, opened):
    """A session's own index (a visitor's key) also waits for the download."""
    from views import resources

    patch_config(monkeypatch, "public_demo", lambda: True)
    monkeypatch.setattr(resources, "visitor_key", lambda: "sk-test-not-a-real-key")
    monkeypatch.setattr(resources, "public_sessions", _OneSession)
    monkeypatch.setattr(resources, "_session_id", lambda: "session-1")
    monkeypatch.setattr(resources.llm, "build_embeddings", lambda **key: object())
    resources.index()
    assert opened == ["fetch", "open"]


def test_outside_the_public_demo_nothing_is_downloaded(monkeypatch, opened):
    """The owner's local app opens its own index and never downloads one."""
    from views import resources

    patch_config(monkeypatch, "public_demo", lambda: False)
    patch_config(monkeypatch, "demo_recording", lambda: False)
    resources.index()
    assert opened == ["open"]
