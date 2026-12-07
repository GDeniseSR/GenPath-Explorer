"""Entry point. Starts the logs first, so that everything after it, imports included, is recorded."""

import logging
import sys

from src.logging_setup import configure_logging, log_file_path


def show_fatal_error(log_path) -> None:
    """A windowed application that fails before it has a window would just disappear."""

    if sys.platform != "win32":
        return

    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            f"GenPath Explorer no ha podido arrancar.\n\nLos detalles están en:\n{log_path}",
            "GenPath Explorer",
            0x10,  # MB_ICONERROR
        )
    except Exception:
        logging.getLogger("main").debug("The error dialog could not be shown.", exc_info=True)


def _write_startup_error() -> None:
    try:
        import tempfile
        import traceback
        from pathlib import Path

        path = Path(tempfile.gettempdir()) / "GenPathExplorer_startup_error.txt"
        path.write_text(traceback.format_exc(), encoding="utf-8")
    
    except Exception:  # noqa: BLE001, S110
        pass


def main() -> int:
    try:
        log_path = configure_logging()

    except Exception:  # noqa: BLE001
        # Without logs there is nowhere to write the reason, except a file in the temp folder.
        _write_startup_error()
        log_path = None
    
    logger = logging.getLogger("main")

    try:
        # Imported here, not at the top: a failing import (a library missing in the build) is
        # then logged with its traceback.
        from src.launcher import Launcher

        Launcher().run()
    
    except Exception:
        logger.critical("The application stopped with an error.", exc_info=True)
        show_fatal_error(log_path or log_file_path())
        return 1

    logger.info("The application closed normally.")
    return 0


if __name__ == "__main__":
    if "--clear-credentials" in sys.argv[1:]:
        from src.explanation.llm_providers import clear_api_keys

        clear_api_keys()
        sys.exit(0)

    sys.exit(main())
