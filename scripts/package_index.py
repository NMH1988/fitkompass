"""Pack the built knowledge base index for the public demo's release asset (T11.56).

Owner, after `python scripts/build_index.py`, with the app stopped:

    python -m scripts.package_index

It copies the index's database with SQLite's backup and compacts the copy (`VACUUM`), so pages
freed by earlier builds, which may still hold the text of chunks no longer in the index, are not
published; refuses an index with another collection, or with a chunk whose source is not in
`data/sources.json`; and packs the database with the one vector folder the index uses into
`config.INDEX_PACKAGE_PATH` (gitignored), with the repo's `ATTRIBUTION.md` and a short
`NOTICE.md` beside them, as the chunks' CC BY licences ask that every copy carry their
credits, licence links and the changes made. It prints the file's size and SHA-256: set
`config.PUBLIC_INDEX_SHA256` to it, and publish that same file under the tag in
`config.PUBLIC_INDEX_URL` only after the compliance review (docs/DEPLOYMENT.md). Packing again
gives other bytes (opening the index changes its database file), so never pack again between
setting the hash and publishing. Makes no network or model call.
"""

import gzip
import hashlib
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

from src import config, observability
from src.rag import store
from src.rag.sources import CHANGES_MADE, ManifestError, load_manifest

_DB_FILE = "chroma.sqlite3"
ATTRIBUTION_FILE = "ATTRIBUTION.md"
NOTICE_FILE = "NOTICE.md"
# Shipped in the package: the chunks are third-party text under their own licences.
NOTICE = (
    "# FitKompass knowledge base index\n\n"
    "This archive holds a search index built from open-access articles. The text of each "
    "chunk is taken from one of the articles listed in ATTRIBUTION.md, which names its "
    "authors, title, year, copyright notice, licence and a link to the licence. Each chunk "
    "keeps the licence of its article (Creative Commons Attribution). Changes made to every "
    f"article: {CHANGES_MADE}. No endorsement by the authors, the journals or the "
    "publishers is implied.\n\n"
    "The FitKompass repository's all-rights-reserved notice does not cover this text.\n"
)
_VECTOR_SCOPE = "VECTOR"


class PackageError(RuntimeError):
    """The index cannot be packed as it is; the message says why (no chunk text)."""


def _read_only(path: Path) -> sqlite3.Connection:
    """Open a SQLite file read-only, so packing never changes the owner's index."""
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def _compact_copy(source: Path, target: Path) -> None:
    """Copy the database with SQLite's backup, then compact the copy so no freed page is left."""
    src = _read_only(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        dst.execute("VACUUM")
        if dst.execute("PRAGMA freelist_count").fetchone()[0] != 0:
            raise PackageError("The copy still has free pages after VACUUM.")
    finally:
        dst.close()
        src.close()


def _check_copy(db: Path, source_ids: set[str]) -> list[str]:
    """Check the copy's collections and sources; return the vector segment folders to pack."""
    conn = _read_only(db)
    try:
        names = {row[0] for row in conn.execute("SELECT name FROM collections")}
        if names != {config.CHROMA_COLLECTION}:
            raise PackageError(f"The index must hold only {config.CHROMA_COLLECTION!r}.")
        found = {
            row[0]
            for row in conn.execute(
                "SELECT DISTINCT string_value FROM embedding_metadata WHERE key = 'source_id'"
            )
        }
        unknown = sorted(found - source_ids)
        if unknown:
            raise PackageError(f"Chunks of sources not in the manifest: {', '.join(unknown)}")
        segments = [
            row[0]
            for row in conn.execute(
                "SELECT id FROM segments WHERE scope = ? ORDER BY id", (_VECTOR_SCOPE,)
            )
        ]
    finally:
        conn.close()
    if len(segments) != 1:
        raise PackageError("The index must have exactly one vector segment.")
    return segments


def _add(tar: tarfile.TarFile, path: Path, name: str) -> None:
    """Add a file or folder with a fixed owner, mode and time, so no local detail is published."""
    info = tar.gettarinfo(str(path), arcname=name)
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = 0
    if info.isdir():
        info.mode = 0o755
        tar.addfile(info)
        return
    info.mode = 0o644
    with path.open("rb") as handle:
        tar.addfile(info, handle)


def package(
    source_dir: Path, out_path: Path, source_ids: set[str], attribution: Path
) -> tuple[int, str]:
    """Pack the index and its notices into out_path; return the file's size and SHA-256."""
    store.check_index(source_dir)
    if not attribution.is_file():
        raise PackageError("ATTRIBUTION.md is missing; run scripts/generate_attribution.py.")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fitkompass-package-") as work:
        db = Path(work) / _DB_FILE
        notice = Path(work) / NOTICE_FILE
        notice.write_text(NOTICE, encoding="utf-8", newline="\n")
        _compact_copy(source_dir / _DB_FILE, db)
        segments = _check_copy(db, source_ids)
        with (
            out_path.open("wb") as raw,
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz,
            tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar,
        ):
            _add(tar, db, _DB_FILE)
            _add(tar, attribution, ATTRIBUTION_FILE)
            _add(tar, notice, NOTICE_FILE)
            for segment in segments:
                folder = source_dir / segment
                if not folder.is_dir():
                    raise PackageError("The index's vector folder is missing.")
                _add(tar, folder, segment)
                for file in sorted(folder.iterdir()):
                    if not file.is_file():
                        raise PackageError("The vector folder holds something that is not a file.")
                    _add(tar, file, f"{segment}/{file.name}")
    data = out_path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def main() -> int:
    """Pack config.CHROMA_DIR into config.INDEX_PACKAGE_PATH and print its size and SHA-256."""
    observability.configure_logging()
    try:
        source_ids = {source.id for source in load_manifest()}
        size, digest = package(
            config.CHROMA_DIR,
            config.INDEX_PACKAGE_PATH,
            source_ids,
            config.PROJECT_ROOT / ATTRIBUTION_FILE,
        )
    except (ManifestError, store.IndexNotReadyError, PackageError) as exc:
        print(f"Not packed: {exc}", file=sys.stderr)
        return 1
    print(f"Packed {config.INDEX_PACKAGE_PATH.name}: {size} bytes")
    print(f"SHA-256: {digest}")
    print("Set config.PUBLIC_INDEX_SHA256 to it; publish the file only after the compliance run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
