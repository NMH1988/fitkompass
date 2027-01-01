"""What a route takes from the server rather than the request (T12.3): the store file, for now.

A test swaps a dependency through `app.dependency_overrides`. T12.4 adds the acting user here,
taken only from the session, never from anything else the request sends.
"""

from pathlib import Path

from src import config


def store_path() -> Path | None:
    """Return the store the API reads: the pages' file, or None in demo mode (no shared store)."""
    return None if config.demo_mode() else config.STORE_PATH
