"""Download the public demo's knowledge base index from its release asset, once (T11.56).

The public demo's host starts with no index (`chroma/` is gitignored), so the first search
downloads the owner's packed index (`config.PUBLIC_INDEX_URL`, made by scripts/package_index.py),
checks its SHA-256 against `config.PUBLIC_INDEX_SHA256` and only then unpacks it into
`config.CHROMA_DIR`. The download goes only to GitHub's hosts over https, with a size cap; the
archive may hold only plain files and folders inside the index's folder. Nothing a visitor sends
reaches it: the URL and the hash are constants. Any failure leaves no index behind and reads as
`IndexNotReadyError` with the code `index.unavailable`; its log line holds a status, never a URL
or an error's text.
"""

import hashlib
import hmac
import logging
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any, Protocol
from urllib.parse import urlsplit

from src import config, llm
from src.rag import store

logger = logging.getLogger(__name__)

# The event of every outcome (src/observability.py).
_EVENT = "index_fetch"
# Read in pieces, so the whole file is never held in memory.
_READ_BYTES = 1024 * 1024
# One download at a time per process: the visitors' sessions are threads of one process.
_LOCK = threading.Lock()


class _FetchError(Exception):
    """A download or unpack step failed; its status is a fixed code that is safe to log."""

    def __init__(self, status: str) -> None:
        """Keep the fixed status code."""
        super().__init__(status)
        self.status = status


class Opener(Protocol):
    """What the download needs from urllib's opener: `open(request, timeout=...)`."""

    def open(self, request: urllib.request.Request, *, timeout: float) -> Any:
        """Open the request and return a response to read from."""


def allowed_url(url: str) -> bool:
    """Return True for an https URL on one of the index's hosts, default port, no user name."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.hostname in config.PUBLIC_INDEX_HOSTS
        and port is None
        and parts.username is None
        and parts.password is None
    )


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to an allowed URL (GitHub sends a release asset to its file host)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Refuse a redirect that leaves the allowed hosts; otherwise follow it as urllib does."""
        if not allowed_url(newurl):
            raise _FetchError("redirect_refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_opener() -> Opener:
    """Return the opener the download uses: urllib's, with checked redirects."""
    return urllib.request.build_opener(_CheckedRedirects)


def ensure_index(persist_dir: Path | None = None, *, opener: Opener | None = None) -> None:
    """Download and unpack the published index into persist_dir unless it already holds one."""
    persist_dir = persist_dir or config.CHROMA_DIR
    with _LOCK:
        if store.index_file_exists(persist_dir):
            return
        started = time.monotonic()
        try:
            _fetch(persist_dir, opener or build_opener())
        except _FetchError as exc:
            _log(exc.status, started)
            raise store.IndexNotReadyError(store.UNAVAILABLE) from None
        except Exception as exc:
            # Any other failure (the network, the disk) is the same "unavailable" to a visitor.
            logger.warning(
                _EVENT, extra={"status": "failed", "diagnostic": llm.error_diagnostic(exc)}
            )
            raise store.IndexNotReadyError(store.UNAVAILABLE) from None
        _log("unpacked", started)


def _fetch(persist_dir: Path, opener: Opener) -> None:
    """Download, check and unpack the index; move it into place only once it is all there."""
    if not config.PUBLIC_INDEX_SHA256:
        raise _FetchError("not_published")
    if not allowed_url(config.PUBLIC_INDEX_URL):
        raise _FetchError("url_refused")
    if persist_dir.exists() and any(persist_dir.iterdir()):
        # Something that is not an index is there; never unpack over it.
        raise _FetchError("folder_not_empty")
    persist_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=persist_dir.parent, prefix=".index-") as work:
        archive = Path(work) / "index.tar.gz"
        _download(archive, opener)
        staging = Path(work) / "index"
        _unpack(archive, staging)
        if not store.index_file_exists(staging):
            raise _FetchError("no_index_file")
        if persist_dir.exists():
            persist_dir.rmdir()
        shutil.move(staging, persist_dir)


def _download(archive: Path, opener: Opener) -> None:
    """Write the asset to archive, refusing a larger file or one whose SHA-256 differs."""
    request = urllib.request.Request(
        config.PUBLIC_INDEX_URL, headers={"User-Agent": "fitkompass-public-demo"}
    )
    digest = hashlib.sha256()
    size = 0
    with (
        opener.open(request, timeout=config.PUBLIC_INDEX_TIMEOUT_SECONDS) as response,
        archive.open("wb") as out,
    ):
        if not allowed_url(response.geturl()):
            raise _FetchError("redirect_refused")
        while piece := response.read(_READ_BYTES):
            size += len(piece)
            if size > config.PUBLIC_INDEX_MAX_BYTES:
                raise _FetchError("too_large")
            digest.update(piece)
            out.write(piece)
    if not hmac.compare_digest(digest.hexdigest(), config.PUBLIC_INDEX_SHA256.lower()):
        raise _FetchError("hash_mismatch")


def _unpack(archive: Path, staging: Path) -> None:
    """Unpack only plain files and folders, within the size cap, into staging."""
    # Runs only on a file whose hash matched, so these checks are a second line behind the hash.
    with tarfile.open(archive, "r:gz") as tar:
        members = tar.getmembers()
        if any(not _plain_member(member) for member in members):
            raise _FetchError("bad_member")
        if sum(member.size for member in members) > config.PUBLIC_INDEX_MAX_UNPACKED_BYTES:
            raise _FetchError("too_large")
        staging.mkdir()
        try:
            # The "data" filter checks each path again as it writes.
            tar.extractall(staging, filter="data")
        except tarfile.FilterError:
            raise _FetchError("bad_member") from None


def _plain_member(member: tarfile.TarInfo) -> bool:
    """Return True for a plain file or folder whose relative name stays inside the folder."""
    name = member.name
    path = PurePosixPath(name)
    return (
        (member.isfile() or member.isdir())
        and bool(name)
        and not path.is_absolute()
        and ".." not in path.parts
        and "\\" not in name
        and ":" not in name
    )


def _log(status: str, started: float) -> None:
    """Write the outcome's status and duration, nothing else."""
    duration_ms = round((time.monotonic() - started) * 1000)
    level = logging.INFO if status == "unpacked" else logging.WARNING
    logger.log(level, _EVENT, extra={"status": status, "duration_ms": duration_ms})
