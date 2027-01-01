"""Build the API (T12.3, D33, D35): versioned routes, the error handlers, the guard, quiet logs.

`create_app()` serves every router under `config.API_PREFIX`. Its OpenAPI document is the web
app's contract (`docs/api/openapi.json`, written by `scripts/export_openapi.py`); the app serves it
at `/openapi.json` only with the development flag (`config.api_docs_on()`), and never serves
FastAPI's `/docs` or `/redoc` pages, which load their scripts from another server. FastAPI's own
OpenTelemetry stays off, as on the chat app (`src/realtime/app.py`): its logs would record an
error's message and stack trace, and its spans the path. The lifespan hook routes uvicorn's and the
web libraries' loggers through the app's JSON formatter at WARNING, as `serve.py`'s does, so no
line holds a client's address or a request's path.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src import config, observability
from src.api import errors
from src.api.routers import health
from src.api.schemas.errors import ErrorBody
from src.api.security import ApiGuard, allowed_hosts

TITLE = "FitKompass API"
VERSION = "1"
OPENAPI_PATH = "/openapi.json"
# FastAPI's own OpenTelemetry spans, metrics and logs are off, whatever the environment says.
_NO_TELEMETRY = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}
# The routers, in the order their operations appear in the OpenAPI document.
ROUTERS = (health.router,)
# Every operation documents the body a refusal really has: a 422's fields, and the same body for
# every other refusal (a foreign Host, 404, 405, 413, 500). The 422 declared here also keeps FastAPI
# from documenting its own (`HTTPValidationError`, with each value and message), which the API
# never sends.
COMMON_RESPONSES: dict[int | str, dict[str, object]] = {
    422: {"model": ErrorBody, "description": "The request is invalid: its fields, never values."},
    "default": {"model": ErrorBody, "description": "Refused or failed: a fixed code, no message."},
}


@asynccontextmanager
async def quiet_library_logs(_app: FastAPI) -> AsyncIterator[None]:
    """Route the library loggers through the JSON formatter at WARNING, from the server's start."""
    # Here and not at import: uvicorn sets its loggers up when the server is built.
    observability.configure_logging()
    observability.capture_library_logs(observability.LIBRARY_LOGGERS)
    yield


def create_app(*, port: int | None = None, docs: bool | None = None) -> FastAPI:
    """Return the API for a server on `port` (default: config); `docs` serves the OpenAPI file."""
    port = config.API_PORT if port is None else port
    serve_openapi = config.api_docs_on() if docs is None else docs
    app = FastAPI(
        title=TITLE,
        version=VERSION,
        openapi_url=OPENAPI_PATH if serve_openapi else None,
        docs_url=None,
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        telemetry=_NO_TELEMETRY,
        lifespan=quiet_library_logs,
    )
    for router in ROUTERS:
        app.include_router(router, prefix=config.API_PREFIX, responses=COMMON_RESPONSES)
    errors.install(app)
    app.add_middleware(ApiGuard, hosts=allowed_hosts(port), max_body=config.API_MAX_BODY_BYTES)
    return app
