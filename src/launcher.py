import contextlib
import json
import sys
import threading
import time

import webview

from src.config import APP_NAME, HOST, PORT, URL
from src.paths import APP_DATA_DIR, SPLASH_HTML_PATH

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
        try:
            webview.start(
                self.boot,
                private_mode=False,
                storage_path=str(APP_DATA_DIR / "pywebview"),
            )
        finally:
            self.stop_server()


    @staticmethod
    def configure_webview(window):
        if sys.platform != "win32":
            return

        try:
            native = getattr(window, "native", None)
            wv = getattr(native, "webview", None)
            if wv is None:
                return

            def apply():
                core = getattr(wv, "CoreWebView2", None)
                if core is not None:
                    core.Settings.AreDefaultContextMenusEnabled = True
                    core.Settings.AreBrowserAcceleratorKeysEnabled = True
                    core.Settings.AreDevToolsEnabled = False
                    core.Settings.IsStatusBarEnabled = False

            if getattr(wv, "InvokeRequired", False):
                from System import Action # type: ignore  # noqa: I001

                wv.BeginInvoke(Action(apply))
            else:
                apply()
        except Exception as exc:  # noqa: BLE001
            print(f"Could not configure webview: {exc!r}") # TODO: add logger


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

            self.show_stage(2, "Preparando la base de datos")
            database = Database()
            seed_sample_folders(database, get_sample_dirs())
            enable_tracing()

            self.show_stage(3, "Cargando anotaciones de genes")
            context = AppContext(database, GeneAnnotations())
            app = create_app(context)

            self.show_stage(4, "Iniciando el servidor")
            self.start_server(app)

            self.show_stage(5, "Listo")
            time.sleep(max(0.0, 1.2 - (time.monotonic() - started)))

            webview.settings["ALLOW_DOWNLOADS"] = True

            main_window = webview.create_window(
                APP_NAME,
                URL,
                width=1400,
                height=900,
                text_select=True,
                zoomable=True,
            )
            if sys.platform == "win32":
                main_window.events.loaded += lambda: self.configure_webview(main_window)
            
            self.loading_window.destroy()
        
        except Exception as exc:  # noqa: BLE001
            print(f"Error al arrancar: {exc!r}")
            self.evaluate_js(f"showError({json.dumps(str(exc))})")

    def start_server(self, app):
        import uvicorn

        # A windowed build has no console, and the default logging of uvicorn needs one.
        options = {} if sys.stderr else {"log_config": None}
        self.server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, **options))
        self.server_thread = threading.Thread(target=self.server.run, daemon=True)
        self.server_thread.start()

        deadline = time.monotonic() + 10
        while not self.server.started:
            if not self.server_thread.is_alive():
                raise RuntimeError(
                    "El servidor interno no ha arrancado. "
                    "Puede que la aplicacion ya este abierta."
                )
            if time.monotonic() >= deadline:
                self.server.should_exit = True
                raise TimeoutError("El servidor interno ha tardado demasiado en arrancar.")
            time.sleep(0.05)

    def stop_server(self):
        if self.server is not None:
            self.server.should_exit = True
            self.server_thread.join(timeout=5)

    def show_stage(self, step, label):
        self.evaluate_js(f"setStage({step},{TOTAL_STAGES},{json.dumps(label)})")

    def evaluate_js(self, code):
        with contextlib.suppress(Exception):
            self.loading_window.evaluate_js(code)