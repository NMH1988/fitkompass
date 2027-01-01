"""Serve the pages under Streamlit: its secrets, its port, and the library loggers under its server.

The part of serving that needs Streamlit, kept out of `src/` so the API imports no Streamlit
(T12.3). `use_streamlit_secrets()` makes `st.secrets` the source `config` reads its secrets from,
so a page, AppTest's own secrets and a host that hands Streamlit its secrets work as before;
app.py and serve.py call it before anything reads a secret.

`serve.py` builds `st.App` for app.py with `chat_routes()` and `quiet_library_logs`, and `streamlit
run serve.py` serves the pages with the chat socket at `config.CHAT_MOUNT_PATH` +
`config.CHAT_SOCKET_PATH`, on the host and port Streamlit serves (bound by `.streamlit/config.toml`
to this machine). The socket shares Streamlit's process, its store and its logging. When the server
has started (the lifespan hook, after uvicorn set up its own loggers), uvicorn's, the web
libraries' and asyncio's loggers write through the app's JSON formatter at WARNING only, so a
handshake line with a client's address (INFO), a request line or a traceback never reaches stderr;
this holds for Streamlit's own socket too. Streamlit's parse of its config while the server runs (a
changed config.toml) gives uvicorn's loggers its console handler at INFO again, so the hook also
registers a receiver that captures them again right after each parse; in between, the capture's
level filter, which the parse leaves in place, drops the records below WARNING, so a connection
accepted during a parse writes no line either (T11.79; what remains in docs/SECURITY.md). The public
demo runs `streamlit run app.py` without the hook: app.py calls `quiet_library_logs_on_pages()`,
which captures them on every run and registers the same receiver, one per process.
"""

import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import streamlit as st
from starlette.routing import Mount
from streamlit import config as streamlit_config

from src import config, observability
from src.realtime import server

# Set by _register_recapture(): the call that removes the hook on Streamlit's config parse, once it
# is registered (one per process, whether serve.py's lifespan hook or app.py registered it).
_RECAPTURE: dict[str, Callable[[], None] | None] = {"disconnect": None}
_RECAPTURE_LOCK = threading.Lock()


class _StreamlitSecrets:
    """Read `st.secrets` at each call, so AppTest's secrets for a run are the ones read."""

    def get(self, name: str) -> object:
        """Return `st.secrets[name]` or None; FileNotFoundError as `st.secrets` raises it."""
        return st.secrets.get(name)


_STREAMLIT_SECRETS = _StreamlitSecrets()


def use_streamlit_secrets() -> None:
    """Make `st.secrets` the source every secret is read from in this process."""
    config.use_secrets_source(_STREAMLIT_SECRETS)


def serving_port() -> int:
    """Return the port Streamlit serves: the one it bound, after moving off a taken one."""
    return int(st.get_option("server.port"))


def chat_routes(store_path: Callable[[], Path]) -> list[Mount]:
    """Return the chat route for st.App, on the store `store_path()` names; mark the process."""
    return server.chat_routes(store_path, serving_port)


@asynccontextmanager
async def quiet_library_logs(_app: object) -> AsyncIterator[None]:
    """Route the library loggers through the JSON formatter from the start and after each parse."""
    # Here and not at import: uvicorn sets its loggers up when the server is built, after serve.py
    # is imported, and would undo this.
    observability.configure_logging()
    observability.capture_library_logs(server.LIBRARY_LOGGERS)
    _register_recapture()
    yield


def quiet_library_logs_on_pages() -> None:
    """Route the library loggers through the JSON formatter now and after each config parse."""
    # For `streamlit run app.py`, which has no lifespan hook (the public demo, T11.62): called on
    # every run, after configure_logging().
    observability.capture_library_logs(server.LIBRARY_LOGGERS)
    _register_recapture()


def _register_recapture() -> None:
    """Capture the library loggers again after each config parse; register once per process."""
    # Streamlit's own parse of its config (at start, and again whenever a config.toml it reads
    # changes) gives uvicorn's loggers its console handler at INFO, which writes the line with a
    # client's address. Streamlit connects its receiver when it is imported, before serve.py's
    # lifespan hook or app.py runs, and calls the receivers in the order they connected, so this
    # one captures the loggers again right after each parse. In between, the capture's level filter
    # drops the records below WARNING (T11.79); this hook is still needed, as without it a WARNING
    # or ERROR record after a parse would be written in Streamlit's own format too, a traceback
    # included.
    with _RECAPTURE_LOCK:
        if _RECAPTURE["disconnect"] is None:
            _RECAPTURE["disconnect"] = streamlit_config.on_config_parsed(
                _capture_again, force_connect=True
            )


def _capture_again() -> None:
    """Route the library loggers through the JSON formatter again (Streamlit's config parse)."""
    observability.capture_library_logs(server.LIBRARY_LOGGERS)
