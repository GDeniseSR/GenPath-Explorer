import json
import logging
import socket
import sys
import threading
import time

import webview

from src.config import APP_NAME, HOST, PORT
from src.paths import APP_DATA_DIR, SPLASH_HTML_PATH

logger = logging.getLogger(__name__)


def patch_webview_context_menu():
    if sys.platform != "win32":
        return

    from webview.platforms import edgechromium

    original = edgechromium.EdgeChrome.on_webview_ready
    module_globals = original.__globals__

    logger = module_globals["logger"]
    _state = module_globals["_state"]
    webview_settings = module_globals["webview_settings"]
    DEFAULT_HTML = module_globals["DEFAULT_HTML"]
    CoreWebView2WebResourceContext = module_globals[
        "CoreWebView2WebResourceContext"
    ]

    def patched_on_webview_ready(self, sender, args):
        if not args.IsSuccess:
            logger.error(
                'WebView2 initialization failed with exception:\n '
                + str(args.InitializationException)
            )
            return

        self.webview.CoreWebView2.SourceChanged += self.on_source_changed
        sender.CoreWebView2.NewWindowRequested += self.on_new_window_request
        sender.CoreWebView2.AddWebResourceRequestedFilter('*', CoreWebView2WebResourceContext.All)
        sender.CoreWebView2.WebResourceResponseReceived += self.on_web_resource_response
        sender.CoreWebView2.WebResourceRequested += self.on_web_resource_request

        if _state['ssl'] or webview_settings['IGNORE_SSL_ERRORS']:
            sender.CoreWebView2.ServerCertificateErrorDetected += self.on_certificate_error

        sender.CoreWebView2.DownloadStarting += self.on_download_starting

        settings = sender.CoreWebView2.Settings
        settings.AreBrowserAcceleratorKeysEnabled = True
        settings.AreDefaultContextMenusEnabled = True
        settings.AreDefaultScriptDialogsEnabled = True
        settings.AreDevToolsEnabled = _state['debug']
        settings.IsBuiltInErrorPageEnabled = True
        settings.IsScriptEnabled = True
        settings.IsWebMessageEnabled = True
        settings.IsStatusBarEnabled = _state['debug']
        settings.IsSwipeNavigationEnabled = False
        settings.IsZoomControlEnabled = True

        if _state['user_agent']:
            settings.UserAgent = _state['user_agent']

        if _state['private_mode']:
            # cookies persist even if UserDataFolder is in memory. We have to delete cookies manually.
            sender.CoreWebView2.CookieManager.DeleteAllCookies()

        if self.pywebview_window.real_url:
            self.load_url(self.pywebview_window.real_url)
        elif self.pywebview_window.html:
            self.html = self.pywebview_window.html
            self.load_html(self.pywebview_window.html, '')
        else:
            self.load_html(DEFAULT_HTML, '')

        if _state['debug'] and webview_settings['OPEN_DEVTOOLS_IN_DEBUG']:
            sender.CoreWebView2.OpenDevToolsWindow()

    edgechromium.EdgeChrome.on_webview_ready = patched_on_webview_ready


LOCK_PATH = APP_DATA_DIR / "app.lock"
ALREADY_OPEN_MESSAGE = "GenPath Explorer ya esta abierto."


class SingleInstanceLock:
    """Exclusive lock on a file, held while the process lives.

    The operating system releases it when the process ends, even after a crash,
    so there is never a stale lock to clean up.
    """

    def __init__(self, path):
        self.path = path
        self._file = None

    def acquire(self) -> bool:
        handle = open(self.path, "a+b")  # noqa: SIM115  Kept open on purpose.
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._file = handle
        return True

    def release(self):
        if self._file is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
            
        except OSError:
            pass
        finally:
            self._file.close()
            self._file = None


def notify_already_running():
    """A windowed build has no console, so the user is told with a native dialog (Windows and macOS)."""
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, ALREADY_OPEN_MESSAGE, "GenPath Explorer", 0x40)
        elif sys.platform == "darwin":
            import subprocess

            # The text is passed as an argument, never spliced into the script.
            script = (
                "on run argv\n"
                'display dialog (item 1 of argv) with title (item 2 of argv) '
                'buttons {"OK"} default button "OK" with icon note\n'
                "end run"
            )
            subprocess.run(
                ["osascript", "-e", script, ALREADY_OPEN_MESSAGE, "GenPath Explorer"],
                check=False,
                timeout=60,
            )

    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not show the dialog: %r", exc)


def _open_exclusive_socket() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: block port hijacking.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:  # POSIX: allow fast rebind after TIME_WAIT, still fails if actively in use.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    return sock


def bind_port(preferred_port: int) -> socket.socket:
    """Bind the preferred port if available, otherwise let the OS pick a free one."""
    sock = _open_exclusive_socket()
    try:
        sock.bind((HOST, preferred_port))
        sock.set_inheritable(True)
        return sock
    except OSError as exc:
        sock.close()
        logger.info("Port %d is unavailable (%s); picking a free port instead.", preferred_port, exc)

    sock = _open_exclusive_socket()
    try:
        sock.bind((HOST, 0))
        sock.set_inheritable(True)
        return sock
    except OSError:
        sock.close()
        raise


# Must match the number of show_stage calls in Launcher.boot (and the loading page).
TOTAL_STAGES = 5


class LoadingWindowApi:
    def close(self):
        for window in list(webview.windows):
            window.destroy()


class Launcher:
    def __init__(self):
        self.server = None
        self.server_thread = None
        self.socket = None
        self.url = None
        self.loading_window = None

        self.instance_lock = SingleInstanceLock(LOCK_PATH)
        self.is_duplicate = not self.instance_lock.acquire()
        if self.is_duplicate:
            logger.warning("Another instance is already running. This one will exit.")
            return

        logger.info("Creating the loading window.")
        self.loading_window = webview.create_window(
            "GenPath Explorer",
            html=SPLASH_HTML_PATH.read_text(encoding="utf-8"),
            width=500,
            height=300,
            frameless=True,
            easy_drag=True,
            resizable=False,
            on_top=True,
            js_api=LoadingWindowApi(),
        )

    def run(self):
        if self.is_duplicate:
            notify_already_running()
            return
        try:
            logger.info("Starting the window system.")
            webview.start(
                self.boot,
                private_mode=True,
                storage_path=str(APP_DATA_DIR / "pywebview"),
            )
            logger.info("The window system has stopped.")
        finally:
            self.stop_server()
            self.instance_lock.release()


    def boot(self):
        try:
            started = time.monotonic()

            # Heavy imports are done here so the loading window is already visible.
            self.show_stage(1, "Cargando librerias")
            from src.app import create_app
            from src.app_context import AppContext
            from src.database import Database
            from src.explanation.tracing import enable_tracing
            from src.gene_annotations import GeneAnnotations
            from src.paths import get_sample_dirs
            from src.samples import seed_sample_folders

            logger.info("Libraries loaded (%.1f s).", time.monotonic() - started)

            self.show_stage(2, "Preparando la base de datos")
            database = Database()
            seed_sample_folders(database, get_sample_dirs())
            enable_tracing()
            logger.info("Database ready (%.1f s).", time.monotonic() - started)

            self.show_stage(3, "Cargando anotaciones de genes")
            context = AppContext(database, GeneAnnotations())
            app = create_app(context)

            self.show_stage(4, "Iniciando el servidor")
            self.start_server(app)

            self.show_stage(5, "Listo")
            time.sleep(max(0.0, 1.2 - (time.monotonic() - started)))

            logger.info("Ready (%.1f s). Opening the main window at %s.", time.monotonic() - started, self.url)
            webview.settings["ALLOW_DOWNLOADS"] = True

            try:
                patch_webview_context_menu()
            except Exception as exc:
                logger.warning("Could not configure webview: %r", exc, exc_info=True)
            
            main_window = webview.create_window(
                APP_NAME,
                self.url,
                width=1400,
                height=900,
                maximized=True,
                text_select=True,
                zoomable=True,
            )
            main_window.events.closed += lambda: logger.info("The main window was closed.")

            self.loading_window.destroy()

        except Exception as exc:
            # The traceback is the reason for this log: the window only shows the message.
            logger.critical("The application could not start: %r", exc, exc_info=True)
            self.evaluate_js(f"showError({json.dumps(str(exc))})")

    def start_server(self, app):
        import uvicorn

        # The default logging of uvicorn needs a console, and a windowed build has none.
        # Without its own config (log_config=None), its loggers go to the handlers of logging_setup.
        # The socket is handed to uvicorn already bound, so no other process can take the port
        # between choosing it and starting the server.
        self.socket = bind_port(PORT)
        port = self.socket.getsockname()[1]
        self.url = f"http://{HOST}:{port}"

        self.server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_config=None))
        self.server_thread = threading.Thread(
            target=self.server.run,
            kwargs={"sockets": [self.socket]},
            name="uvicorn",
            daemon=True,
        )
        logger.info("Starting the server at %s.", self.url)
        self.server_thread.start()

        deadline = time.monotonic() + 10
        while not self.server.started:
            if not self.server_thread.is_alive():
                # The reason (for example a port in use) was logged by uvicorn just before.
                logger.error("The server thread ended before the server started.")
                raise RuntimeError("El servidor interno no ha arrancado.")
            if time.monotonic() >= deadline:
                logger.error("The server did not start in 10 seconds.")
                self.server.should_exit = True
                raise TimeoutError("El servidor interno ha tardado demasiado en arrancar.")
            time.sleep(0.05)

        logger.info("The server is running.")

    def stop_server(self):
        if self.server is not None:
            logger.info("Stopping the server.")
            self.server.should_exit = True
            self.server_thread.join(timeout=5)
            if self.server_thread.is_alive():
                logger.warning("The server did not stop in 5 seconds.")
            else:
                logger.info("The server has stopped.")
        if self.socket is not None:
            self.socket.close()
            self.socket = None

    def show_stage(self, step, label):
        self.evaluate_js(f"setStage({step},{TOTAL_STAGES},{json.dumps(label)})")

    def evaluate_js(self, code):
        try:
            self.loading_window.evaluate_js(code)
        except Exception as exc:  # noqa: BLE001  The loading window may already be closed.
            logger.debug("The loading window did not run the script: %r", exc)