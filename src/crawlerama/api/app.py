"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from crawlerama import __version__
from crawlerama.api.assistant import Assistant
from crawlerama.api.routes import router
from crawlerama.config import Settings, get_settings
from crawlerama.services.pipeline import ConflictError, RunManager, Services, default_services
from crawlerama.storage import RunNotFoundError, RunStore

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    manager = RunManager(
        settings, RunStore(settings.workspace_dir), services or default_services(settings)
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        manager.recover()
        yield
        await manager.shutdown()

    app = FastAPI(title="Crawlerama", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.manager = manager
    app.state.assistant = Assistant(manager, settings)

    # This server holds credentials and starts browsers, so it only answers requests addressed
    # to it by name. That stops other websites reaching it through DNS rebinding.
    local_only = settings.host in {"127.0.0.1", "localhost", "::1"}
    allowed_hosts = ["127.0.0.1", "localhost", "[::1]", "testserver"] if local_only else ["*"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    @app.exception_handler(RunNotFoundError)
    async def _not_found(_: Request, __: RunNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "Not found."}, status_code=404)

    @app.exception_handler(ConflictError)
    async def _conflict(_: Request, error: ConflictError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409)

    app.include_router(router)
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app
