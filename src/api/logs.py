"""The page writes its errors in the same log file as the server."""

import logging
import threading
import time

from fastapi import APIRouter, Response

from src.api.models.log_models import FrontendLogEntry

router = APIRouter(tags=["logs"])

# The logger name is "frontend", not this module: the lines show where they come from.
frontend_logger = logging.getLogger("frontend")
logger = logging.getLogger(__name__)

LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}

# A page stuck in an error loop must not fill the log (nor the disk).
MAX_ENTRIES_PER_MINUTE = 60

_window_start = 0.0
_window_count = 0
_dropped = 0
_lock = threading.Lock()


def _allowed() -> bool:
    global _window_start, _window_count, _dropped

    with _lock:
        now = time.monotonic()
        if now - _window_start >= 60:
            if _dropped:
                logger.warning("%d messages of the page were dropped (too many).", _dropped)
            _window_start, _window_count, _dropped = now, 0, 0

        if _window_count >= MAX_ENTRIES_PER_MINUTE:
            _dropped += 1
            return False

        _window_count += 1
        return True


def _one_line(text: str) -> str:
    """A message cannot add lines to the log that look like other records."""

    return text.replace("\r", "").replace("\n", "\\n")


@router.post("/log", status_code=204)
def log_from_frontend(entry: FrontendLogEntry) -> Response:
    """Write a message of the page in the log. It never fails, and it returns nothing."""

    if _allowed():
        where = f" at {entry.source}:{entry.line}:{entry.column}" if entry.source else ""
        page = f" (page {entry.page})" if entry.page else ""
        stack = "\n" + "\n".join(f"    {line}" for line in entry.stack.splitlines()) if entry.stack else ""

        frontend_logger.log(
            LEVELS[entry.level], "%s%s%s%s", _one_line(entry.message), where, page, stack
        )

    return Response(status_code=204)
