"""FastAPI app factory for the designer. `rulekit serve --project P`."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import ServerState, build_router
from .help import build_help_router

STATIC = Path(__file__).parent / "static"


def create_app(project_root: Path) -> FastAPI:
    state = ServerState(project_root)
    app = FastAPI(title="rulekit designer", docs_url="/api/docs-ui")
    app.include_router(build_router(state, background_reads=True))
    app.include_router(build_help_router())

    @app.middleware("http")
    async def no_stale_ui(request, call_next):
        # a live-edit dev tool must never serve yesterday's app.js: without
        # Cache-Control the browser heuristically caches static files and a
        # UI fix silently doesn't arrive until a hard reload
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith(("/static", "/help")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def serve(project_root: Path, host: str = "127.0.0.1", port: int = 8321) -> None:
    import uvicorn

    # Use the same opt-out and trusted local JSON cache as validation.
    os.environ.setdefault("RULEKIT_CACHE_DIR", str(Path.cwd() / ".rulekit-cache" / "designer"))
    uvicorn.run(
        create_app(project_root), host=host, port=port, log_level="warning",
        timeout_graceful_shutdown=2,
    )
