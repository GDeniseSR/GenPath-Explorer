"""A log line for each API request that matters, and for every failed one."""

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

# A request slower than this is logged even if it went well.
SLOW_REQUEST_SECONDS = 3.0

# Requests that are slow by design (a stream that lasts as long as the explanation).
LONG_PATH_PARTS = ("/api/explanation/",)

# Requests that are not worth a line when they go well.
QUIET_PATH = "/api/log"


class RequestLogMiddleware:
    """Logs the requests of the API: method, path (no query, no body), status and time.

    - 5xx: ERROR. 4xx: WARNING. They are the ones to look at.
    - Requests that change something (POST, PUT, DELETE): INFO, as the trail of what the user did.
    - Other requests: DEBUG, unless they are slow.
    The files of the page (everything outside /api) are not logged.

    It is a plain ASGI middleware, not BaseHTTPMiddleware, so the event streams are not buffered.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status: int | None = None
        crashed: Exception | None = None

        async def send_and_remember(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_remember)
        except Exception as error:
            crashed = error
            raise
        finally:
            self._log(scope, status, time.perf_counter() - started, crashed)

    @staticmethod
    def _log(scope: Scope, status: int | None, seconds: float, crashed: Exception | None) -> None:
        method, path = scope["method"], scope["path"]

        if crashed is not None:
            # No traceback: uvicorn logs it right after ("Exception in ASGI application").
            logger.error("%s %s crashed after %.2f s: %r", method, path, seconds, crashed)
            return

        if status is None:
            # The client left before there was a response.
            logger.info("%s %s: no response sent (%.2f s).", method, path, seconds)
            return

        if status >= 500:
            level = logging.ERROR
        elif status >= 400:
            level = logging.WARNING
        elif path == QUIET_PATH:
            level = logging.DEBUG  # The page reporting its own errors: the report is the log line.
        elif method in ("POST", "PUT", "DELETE", "PATCH"):  # noqa: SIM114
            level = logging.INFO
        elif seconds >= SLOW_REQUEST_SECONDS and not any(part in path for part in LONG_PATH_PARTS):
            level = logging.INFO
        else:
            level = logging.DEBUG

        logger.log(level, "%s %s -> %d (%.2f s)", method, path, status, seconds)
