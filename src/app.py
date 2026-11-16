from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api import analysis, data, explanation
from src.app_context import AppContext
from src.paths import FRONTEND_DIR, INDEX_HTML_PATH


def create_app(context: AppContext):
    app = FastAPI()
    app.state.context = context

    app.include_router(analysis.router, prefix="/api")
    app.include_router(data.router, prefix="/api")
    app.include_router(explanation.router, prefix="/api")

    if FRONTEND_DIR.is_dir():
        app.mount(
            "/",
            StaticFiles(directory=FRONTEND_DIR, html=True),
            name="frontend",
        )
    else:
        @app.get("/", include_in_schema=False)
        def serve_index():
            if not INDEX_HTML_PATH.is_file():
                raise HTTPException(status_code=404, detail="Frontend not found.")
            return FileResponse(INDEX_HTML_PATH, media_type="text/html")

    return app