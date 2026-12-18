"""The API's error answers (T12.3): a fixed body with a code, never a message, a value or a trace.

Every refusal gets `{"error": {"code": ...}}` with the code of its status (`STATUS_CODES`); an
invalid request also names its fields, by where they are and Pydantic's error type, never by their
value (an unknown field is named by its parent, as its name is the client's own text). An error
nothing caught is handled once, by `unexpected()`, called from the outermost guard
(`src/api/security.py`): it logs the `api_error` event with `llm.error_diagnostic(exc)` only, as
the pages' errors do (T11.74), and answers 500; so uvicorn never sees the error and writes no
traceback.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from src import llm

logger = logging.getLogger(__name__)

# The code each refused status answers with; a status not listed answers HTTP_ERROR.
STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    409: "conflict",
    413: "body_too_large",
    415: "unsupported_media_type",
    422: "invalid_request",
    429: "too_many_requests",
    503: "unavailable",
}
HTTP_ERROR = "http_error"
INTERNAL_ERROR = "internal_error"
BAD_HOST = "bad_host"
STORE_UNAVAILABLE = "store_unavailable"
# Pydantic's type for a field the model does not have (extra="forbid").
_EXTRA_FIELD = "extra_forbidden"


class ApiError(Exception):
    """A refusal a router raises: its status and a fixed code, never a message."""

    def __init__(self, status: int, code: str) -> None:
        """Keep the status and the code."""
        super().__init__(code)
        self.status = status
        self.code = code


def response(
    status: int,
    code: str,
    *,
    fields: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Return the error answer: the fixed body with its code (and the fields of a 422)."""
    detail: dict[str, object] = {"code": code}
    if fields is not None:
        detail["fields"] = fields
    return JSONResponse({"error": detail}, status_code=status, headers=headers)


def _field(error: dict) -> dict[str, str]:
    """Return where a validation error is and its type; an unknown field is named by its parent."""
    location = [str(part) for part in error.get("loc", ())]
    kind = str(error.get("type", "invalid"))
    if kind == _EXTRA_FIELD and location:
        location = location[:-1]
    return {"field": ".".join(location), "type": kind}


async def _http_error(_request: Request, exc: HTTPException) -> JSONResponse:
    """Answer a refusal (a 404, a 405, a body too large) with its status's code, not its detail."""
    # Only the Allow header of a 405 is kept: every header an exception carries is the server's own.
    allow = next((v for k, v in (exc.headers or {}).items() if k.lower() == "allow"), None)
    headers = {"allow": allow} if allow else None
    return response(exc.status_code, STATUS_CODES.get(exc.status_code, HTTP_ERROR), headers=headers)


async def _invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Answer an invalid request with 422 and its fields, never the values sent."""
    return response(422, STATUS_CODES[422], fields=[_field(error) for error in exc.errors()])


async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
    """Answer a router's refusal with its status and code."""
    return response(exc.status, exc.code)


def unexpected(exc: BaseException) -> JSONResponse:
    """Log an error nothing caught by its diagnostic only, and answer 500 with a fixed body."""
    logger.error("api_error", extra={"diagnostic": llm.error_diagnostic(exc)})
    return response(500, INTERNAL_ERROR)


def install(app: FastAPI) -> None:
    """Give the app the handlers of every refusal (the unexpected error is the guard's)."""
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(ApiError, _api_error)
