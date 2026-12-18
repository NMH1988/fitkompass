"""The API's outermost guard (T12.3): the Host check, the body limit, the headers, the last catch.

One plain ASGI middleware, so it sees every answer, a refusal of its own and a 500 included:

- **Host:** a request whose `Host` is not this server's (the local hosts on the API's port, or a
  public origin's host) gets 400 `bad_host` before anything else runs, so a page that rebinds its
  own name to this machine (DNS rebinding) reaches no route.
- **Body:** a declared `Content-Length` above `config.API_MAX_BODY_BYTES` gets 413 before the body
  is read; a body that grows past it while it is read raises the same 413 from inside the read, so
  the route stops there.
- **Headers:** every answer gets `config.API_SECURITY_HEADERS` (HSTS, `nosniff`, the referrer and
  permissions policies, `Cache-Control: no-store`, a CSP for a JSON answer).
- **The last catch:** an error nothing else caught is logged by its diagnostic only and answered
  with a fixed 500 (`errors.unexpected()`), so it never reaches uvicorn's own log.
"""

from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src import config
from src.api import errors


class BodyTooLarge(HTTPException):
    """The body grew past the limit while it was read: a 413 that FastAPI lets through."""

    def __init__(self) -> None:
        """Make a 413 with no detail; the answer's body is the fixed one."""
        super().__init__(status_code=413)


def allowed_hosts(port: int) -> frozenset[str]:
    """Return the `Host` values the API answers: the local hosts on its port, the public hosts."""
    local = {f"{host}:{port}" for host in config.CHAT_LOCAL_HOSTS}
    public = {urlsplit(origin).netloc for origin in config.CHAT_PUBLIC_ORIGINS}
    return frozenset(local | public)


def _with_headers(message: Message, extra: Iterable[tuple[str, str]]) -> Message:
    """Return the start of an answer with the security headers it does not set itself."""
    raw = list(message.get("headers", []))
    present = {name.lower() for name, _ in raw}
    raw += [(n.encode(), value.encode()) for n, value in extra if n.encode() not in present]
    return {**message, "headers": raw}


class ApiGuard:
    """Check the Host and the body's size, add the headers, and catch what nothing else caught."""

    def __init__(self, app: ASGIApp, *, hosts: frozenset[str], max_body: int) -> None:
        """Wrap the app with the hosts it answers and the largest body it reads."""
        self.app = app
        self.hosts = hosts
        self.max_body = max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Guard one HTTP request; pass anything else (the lifespan) through."""
        if scope["type"] != "http":
            # The lifespan. The API has no socket; one would need its own Origin and Host check
            # before it is accepted, as the chat socket has (src/realtime/app.py).
            await self.app(scope, receive, send)
            return
        started = False

        async def send_guarded(message: Message) -> None:
            """Send a part of the answer, the start with the security headers."""
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message = _with_headers(message, config.API_SECURITY_HEADERS)
            await send(message)

        refusal = self._refusal(Headers(scope=scope))
        if refusal is not None:
            await errors.response(*refusal)(scope, receive, send_guarded)
            return
        read = 0

        async def receive_limited() -> Message:
            """Receive a part of the body; past the limit, raise the 413 inside the read."""
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > self.max_body:
                    raise BodyTooLarge()
            return message

        try:
            await self.app(scope, receive_limited, send_guarded)
        except BodyTooLarge:  # read outside a route's own body parsing
            if not started:
                await errors.response(413, errors.STATUS_CODES[413])(scope, receive, send_guarded)
        except Exception as exc:  # noqa: BLE001 - the one place every other error ends
            answer = errors.unexpected(exc)
            if not started:
                await answer(scope, receive, send_guarded)

    def _refusal(self, headers: Headers) -> tuple[int, str] | None:
        """Return the status and code a request is refused with before it runs, or None."""
        if headers.get("host", "").lower() not in self.hosts:
            return 400, errors.BAD_HOST
        declared = headers.get("content-length")
        if declared is None:
            return None
        # ASCII digits only, and not so many that int() refuses them (Python's digit limit).
        if not (declared.isascii() and declared.isdigit() and len(declared) <= 20):
            return 400, errors.STATUS_CODES[400]
        if int(declared) > self.max_body:
            return 413, errors.STATUS_CODES[413]
        return None
