import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.api import analysis, data, explanation, logs
from src.app_context import AppContext
from src.paths import FRONTEND_DIR
from src.request_logging import RequestLogMiddleware
from src.security import SecurityMiddleware, allowed_hosts_from_env

logger = logging.getLogger(__name__)


class FrontendFiles(StaticFiles):
    """Never reuse a cached copy without asking the server first."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(context: AppContext):
    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.context = context
    app.add_middleware(SecurityMiddleware, allowed_hosts=allowed_hosts_from_env())
    app.add_middleware(RequestLogMiddleware)

    app.include_router(analysis.router, prefix="/api")
    app.include_router(data.router, prefix="/api")
    app.include_router(explanation.router, prefix="/api")
    app.include_router(logs.router, prefix="/api")

    if FRONTEND_DIR.is_dir():
        app.mount("/", FrontendFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    else:
        # The window would open on a "not found" page. Usually a file missing in the build.
        logger.critical("The frontend folder %s does not exist: the page cannot be shown.", FRONTEND_DIR)

    return app