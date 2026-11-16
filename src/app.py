from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.api import analysis, data, explanation
from src.app_context import AppContext
from src.paths import FRONTEND_DIR


def create_app(context: AppContext):
    app = FastAPI()
    app.state.context = context

    app.include_router(analysis.router, prefix="/api")
    app.include_router(data.router, prefix="/api")
    app.include_router(explanation.router, prefix="/api")

    if FRONTEND_DIR.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

    return app