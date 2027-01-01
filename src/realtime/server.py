"""The chat app's routes for a host server, and the library loggers that server writes to.

`streamlit run serve.py` mounts the chat app on Streamlit's own server (T11.4b, D24): one process,
one port, one command. `views/serving.py` holds the part that needs Streamlit (the port Streamlit
serves, the lifespan hook and the hook on Streamlit's config parse) and passes the port here, so
this module, like the rest of `src/`, imports no Streamlit (T12.3); the API (`src/api/`) routes the
same library loggers. `streamlit run app.py` alone serves the pages without the socket, and the
Messages page says real-time messages are off (`mounted()`). The chat routes run no model, so
nothing they do is traced.
"""

from collections.abc import Callable
from pathlib import Path

from starlette.routing import Mount

from src import config, observability
from src.realtime import page
from src.realtime.app import create_app

# The loggers the host server writes to (kept in observability, which the API reads them from too).
LIBRARY_LOGGERS = observability.LIBRARY_LOGGERS

# Set by chat_routes(): read by the Messages page to tell a run with the socket from one without.
_MOUNTED = {"chat": False}


def mounted() -> bool:
    """Return True if this process serves the chat socket (started through serve.py)."""
    return _MOUNTED["chat"]


def chat_routes(store_path: Callable[[], Path], port: Callable[[], int]) -> list[Mount]:
    """Return the chat route on the store `store_path()` names, for pages on `port()`; mark it."""
    _MOUNTED["chat"] = True

    def current_origins() -> frozenset[str]:
        """Return the origins allowed to open the socket now (the port is read at each check)."""
        return page.allowed_origins(port())

    return [Mount(config.CHAT_MOUNT_PATH, app=create_app(store_path, current_origins))]
