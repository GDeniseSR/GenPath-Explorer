"""Where the logs of the application go, and what is always recorded.

Call configure_logging() once, first thing in the entry point (main.py). It must run before the
heavy imports, so a failing import is also logged.

What it sets up:
    - A rotating log file in the application data folder (logs/genpath_explorer.log).
    - The level of our loggers (INFO, or GENPATH_LOG_LEVEL). Third-party libraries stay at
      WARNING, so their debug output (HTTP headers, prompts) never reaches the file.
    - The hooks for what would otherwise vanish: unhandled exceptions (also in threads), warnings,
      native crashes (faulthandler) and the output to stdout and stderr when they do not exist.
    - A run id: every line of one explanation carries [expl xxxxxxxx], also in worker threads.
    - A formatter that hides API keys, in case one reaches a message or a traceback.
"""

import contextvars
import faulthandler
import logging
import logging.handlers
import os
import platform
import re
import sys
import tempfile
import threading
import uuid
from importlib import metadata
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

from src.config import APP_NAME
from src.paths import (
    APP_DATA_DIR,
    APP_DIR,
    BUNDLE_DIR,
    BUNDLED_SAMPLES_DIR,
    EXTERNAL_SAMPLES_DIR,
    FRONTEND_DIR,
    GENE_ANNOTATIONS_PATH,
    SPLASH_HTML_PATH,
)

LOG_FILE_NAME = "genpath_explorer.log"
CRASH_FILE_NAME = "native_crash.log"
MAX_LOG_BYTES = 1_000_000
LOG_BACKUPS = 5  # Up to 6 MB of logs in total.

LEVEL_VARIABLE = "GENPATH_LOG_LEVEL"
DEFAULT_LEVEL = "INFO"

# The loggers that follow GENPATH_LOG_LEVEL. Everything else (httpx, groq, google, langchain,
# mlflow...) stays at WARNING. "src" is every module of the application.
APP_LOGGERS = ("src", "main", "frontend", "stdout", "stderr", "uvicorn", "pywebview")

# Packages whose versions go in the first lines of every run. A missing one in a packaged build
# usually means a missing hidden import or metadata.
REPORTED_PACKAGES = (
    "fastapi", "starlette", "uvicorn", "pydantic", "pandas", "openpyxl", "pywebview", "pythonnet",
    "langchain-core", "langgraph", "langchain-google-genai", "langchain-groq", "groq",
    "google-genai", "keyring", "platformdirs", "mlflow",
)

logger = logging.getLogger(__name__)

# The id of the explanation that is running. "" outside of one. See TraceRun and the log format.
run_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("run_id", default="")

_configured = False
_crash_file: TextIO | None = None  # Kept open: faulthandler writes to it when Python dies.


def new_run_id() -> str:
    return uuid.uuid4().hex[:8]


# ------------------------------------------------------------------ format

# (pattern, replacement). The first group, when there is one, is kept: only the secret is replaced.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "AIza***"),  # Google API keys.
    (re.compile(r"gsk_[0-9A-Za-z]{20,}"), "gsk_***"),  # Groq API keys.
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-~+/=]{8,}"), r"\1***"),
    (re.compile(r"(?i)(x-goog-api-key[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"), r"\1***"),
    # "api_key = <long token>". Short values and code (api_key = keyring.get(...)) are kept: a
    # traceback line must stay readable.
    (re.compile(r"(?i)(api[_-]?key[\"']?\s*[:=]\s*[\"']?)[A-Za-z0-9_\-]{16,}(?![\w.(])"), r"\1***"),
    (re.compile(r"(?i)([?&]key=)[^&\s\"']+"), r"\1***"),
)


def redact_secrets(text: str) -> str:
    """The text without API keys. A safety net: the keys are SecretStr and are not logged on
    purpose, but a provider can echo one in an error, and a library can log its headers."""

    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class LogFormatter(logging.Formatter):
    """One line per record (plus the traceback), with the run id and without secrets."""

    def __init__(self):
        super().__init__(
            "%(asctime)s %(levelname)-7s %(threadName)s %(name)s%(run_tag)s: %(message)s"
        )

    def format(self, record: logging.LogRecord) -> str:
        run_id = run_id_var.get()
        record.run_tag = f" [expl {run_id}]" if run_id else ""
        return redact_secrets(super().format(record))


# ------------------------------------------------------------------ streams

class _LogStream:
    """Stands in for a missing sys.stdout or sys.stderr, so what is written to it is logged."""

    encoding = "utf-8"
    errors = "replace"

    def __init__(self, name: str, level: int):
        self._logger = logging.getLogger(name)
        self._level = level
        self._buffer = ""
        self._busy = threading.local()

    def write(self, text: str) -> int:
        # A handler that fails writes its error to sys.stderr: do not log that error again.
        if getattr(self._busy, "active", False):
            return len(text)
        self._busy.active = True
        try:
            self._buffer += text
            *lines, self._buffer = self._buffer.split("\n")
            for line in lines:
                if line.strip():
                    self._logger.log(self._level, line.rstrip())
        finally:
            self._busy.active = False
        return len(text)

    def flush(self) -> None:
        if self._buffer.strip():
            self._logger.log(self._level, self._buffer.rstrip())
        self._buffer = ""

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        raise OSError("A log stream has no file descriptor.")


# ------------------------------------------------------------------ setup

def log_directory() -> Path:
    return APP_DATA_DIR / "logs"


def log_file_path() -> Path:
    return log_directory() / LOG_FILE_NAME


def configure_logging() -> Path | None:
    """Sets up the logs. Safe to call twice. Returns the log file, or None if there is none."""

    global _configured
    if _configured:
        return log_file_path()
    _configured = True

    formatter = LogFormatter()
    root = logging.getLogger()
    root.setLevel(logging.WARNING)

    log_path = _add_file_handler(root, formatter)

    # Before the streams are replaced: a real console, when there is one (development).
    if sys.stderr is not None:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(formatter)
        root.addHandler(console)

    level = _level_from_environment()
    for name in APP_LOGGERS:
        logging.getLogger(name).setLevel(level)
    # The access log of uvicorn has every request, also the ones of the page assets.
    # The application logs the requests it cares about (see app.RequestLogMiddleware).
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    logging.captureWarnings(True)
    _install_hooks()
    _replace_missing_streams()

    if log_path is not None:
        _enable_crash_dump(log_path.parent)

    _log_startup(log_path, level)
    return log_path


def _level_from_environment() -> int:
    name = os.environ.get(LEVEL_VARIABLE, DEFAULT_LEVEL).strip().upper()
    level = logging.getLevelNamesMapping().get(name)
    return level if isinstance(level, int) else logging.INFO


def _add_file_handler(root: logging.Logger, formatter: logging.Formatter) -> Path | None:
    """A rotating file in the data folder, or in the temp folder if that one cannot be written."""

    candidates = (log_directory(), Path(tempfile.gettempdir()) / APP_NAME)
    for directory in candidates:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / LOG_FILE_NAME
            handler = logging.handlers.RotatingFileHandler(
                path, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
            )
        except OSError:
            continue
        handler.setFormatter(formatter)
        root.addHandler(handler)
        return path

    root.addHandler(logging.NullHandler())
    return None


def _install_hooks() -> None:
    """Unhandled exceptions end in the log, not in a stderr that may not exist."""

    def log_exception(
        kind: type[BaseException], error: BaseException, traceback: TracebackType | None
    ) -> None:
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, error, traceback)
            return
        logging.getLogger("main").critical(
            "Unhandled exception.", exc_info=(kind, error, traceback)
        )

    def log_thread_exception(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit or args.exc_value is None:
            return
        name = args.thread.name if args.thread else "unknown thread"
        logging.getLogger("main").critical(
            "Unhandled exception in thread %s.",
            name,
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    def log_unraisable(args: Any) -> None:  # sys.UnraisableHookArgs exists only for type checkers.
        logging.getLogger("main").error(
            "Exception that could not be raised (%s): %r",
            args.err_msg or "no message",
            args.object,
            exc_info=(
                (args.exc_type, args.exc_value, args.exc_traceback) if args.exc_value else None
            ),
        )

    sys.excepthook = log_exception
    threading.excepthook = log_thread_exception
    sys.unraisablehook = log_unraisable


def _replace_missing_streams() -> None:
    if sys.stdout is None:
        sys.stdout = _LogStream("stdout", logging.INFO)  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = _LogStream("stderr", logging.ERROR)  # type: ignore[assignment]


def _enable_crash_dump(directory: Path) -> None:
    """Python's own crash dump (a segfault in a C library or in .NET) goes to a file.

    A dump left by the previous run is copied to the log first, because nothing else can say that
    the application died.
    """

    global _crash_file

    path = directory / CRASH_FILE_NAME
    try:
        if path.is_file() and path.stat().st_size > 0:
            dump = path.read_text(encoding="utf-8", errors="replace")[-20_000:]
            logging.getLogger("main").error(
                "The previous run ended with a native crash:\n%s", dump.rstrip()
            )
        _crash_file = path.open("w", encoding="utf-8")
        faulthandler.enable(file=_crash_file, all_threads=True)
    except (OSError, RuntimeError, ValueError):
        logger.warning("The crash dump could not be enabled.", exc_info=True)


# ------------------------------------------------------------------ startup report

def _log_startup(log_path: Path | None, level: int) -> None:
    logger.info("=" * 60)
    logger.info(
        "%s starting. Python %s on %s. Frozen: %s. Log level: %s.",
        APP_NAME,
        platform.python_version(),
        platform.platform(),
        bool(getattr(sys, "frozen", False)),
        logging.getLevelName(level),
    )
    logger.info("Log file: %s", log_path or "none (the log folder cannot be written)")
    logger.info("Data folder: %s", APP_DATA_DIR)
    logger.info("Bundle folder: %s. Application folder: %s", BUNDLE_DIR, APP_DIR)
    logger.info("Executable: %s. Working folder: %s", sys.executable, Path.cwd())
    _log_resources()

    # Slow (the package metadata and the keyring backend take seconds): the window must not wait.
    threading.Thread(target=_log_slow_facts, name="startup-report", daemon=True).start()


def _log_slow_facts() -> None:
    _log_packages()
    _log_keyring()


def _log_resources() -> None:
    """The files that the build must include. A missing one is the usual failure of a package."""

    required = (
        ("frontend", FRONTEND_DIR, True),
        ("splash page", SPLASH_HTML_PATH, False),
        ("gene annotations", GENE_ANNOTATIONS_PATH, False),
        ("bundled samples", BUNDLED_SAMPLES_DIR, True),
    )
    for label, path, is_folder in required:
        found = path.is_dir() if is_folder else path.is_file()
        if found:
            logger.info("Resource found: %s (%s)", label, path)
        else:
            logger.error("Resource MISSING: %s (%s). Is it in the build?", label, path)

    logger.info(
        "External samples folder: %s (%s)",
        EXTERNAL_SAMPLES_DIR,
        "found" if EXTERNAL_SAMPLES_DIR.is_dir() else "not there, it is optional",
    )


def _log_packages() -> None:
    versions = []
    for package in REPORTED_PACKAGES:
        try:
            versions.append(f"{package} {metadata.version(package)}")
        except metadata.PackageNotFoundError:
            versions.append(f"{package} -")
        except Exception:  # noqa: BLE001  A broken package must not stop the application.
            versions.append(f"{package} ?")
    logger.info("Packages (- means no metadata found): %s", ", ".join(versions))


def _log_keyring() -> None:
    """The API keys live in the OS keyring. A packaged build can lose its backend."""

    try:
        import keyring

        backend = keyring.get_keyring()
        logger.info("Keyring backend: %s.%s", type(backend).__module__, type(backend).__name__)
        
    except Exception:
        logger.warning("The keyring backend could not be found.", exc_info=True)
