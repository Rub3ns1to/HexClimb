"""FastAPI entrypoint serving REST endpoints and the static dark-gaming SPA."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.routes import router as api_router
from backend.config import FRONTEND_DIR, get_settings
from backend.services.cache_db import CacheDB


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite cache directory and schema on startup."""
    settings = get_settings()
    cache_db = CacheDB(settings.resolved_db_path)
    cache_db.init_db()
    app.state.cache_db = cache_db
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="HexClimb",
        description="Prescriptive League of Legends ranked planner with Monte Carlo & AI Coach.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.include_router(api_router, prefix="/api")

    static_dir = FRONTEND_DIR / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/favicon.ico", include_in_schema=False)
    async def serve_favicon() -> FileResponse:
        return FileResponse(
            str(FRONTEND_DIR / "static" / "img" / "favicon.svg"),
            media_type="image/svg+xml",
        )

    @app.get("/", include_in_schema=False)
    async def serve_spa() -> FileResponse:
        return FileResponse(str(FRONTEND_DIR / "index.html"))

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run(
        "backend.main:app",
        host=cfg.app_host,
        port=cfg.app_port,
        reload=False,
    )
