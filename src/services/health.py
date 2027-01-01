"""Whether the API can serve (T12.3): the store opens, in write-ahead log mode, beside the pages.

Outside demo mode the API reads and writes the pages' store file (`config.STORE_PATH`), which
`db.connect()` switches to WAL so both processes use it at once. In demo mode the pages keep their
made-up users in a temporary store of their own process, which the API cannot share; the API then
opens no store at all until T12.4 gives it the demo's users.
"""

from pathlib import Path

from src import account


def store_ready(store_path: Path | None) -> bool:
    """Return True if the store at `store_path` opens and migrates; True with no store (demo)."""
    if store_path is None:
        return True
    try:
        with account.open_store(store_path):
            pass
    except account.StoreUnavailable:  # logged by open_store with the error's class name only
        return False
    return True
