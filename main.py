import threading
import time

import uvicorn
import webview

from src.app import create_app
from src.app_context import AppContext
from src.database import Database
from src.gene_annotations import GeneAnnotations
from src.paths import APP_DATA_DIR, get_sample_dirs
from src.samples import seed_sample_folders


def main():
    database = Database()
    seed_sample_folders(database, get_sample_dirs())

    gene_annotations = GeneAnnotations()
    context = AppContext(database, gene_annotations)

    app = create_app(context)

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=8000)
    )

    server_thread = threading.Thread(
        target=server.run,
        daemon=True
    )
    server_thread.start()

    timeout = 10
    deadline = time.monotonic() + timeout

    while not server.started:
        if not server_thread.is_alive():
            raise RuntimeError("Uvicorn failed to start.")

        if time.monotonic() >= deadline:
            server.should_exit = True
            raise TimeoutError("Uvicorn startup timed out.")

        time.sleep(0.05)

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            "GenPath Explorer",
            "http://127.0.0.1:8000"
        )
        webview.start(private_mode=False, storage_path=str(APP_DATA_DIR/"pywebview"))

    finally:
        server.should_exit = True
        server_thread.join(timeout=5)


if __name__ == "__main__":
    main()