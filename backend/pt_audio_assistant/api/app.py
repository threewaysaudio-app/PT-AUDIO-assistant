from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from pt_audio_assistant import __version__
from pt_audio_assistant.api.routes import ai_tools, connection, deliverables, ingest, revisions
from pt_audio_assistant.config import settings
from pt_audio_assistant.services.session_store import StudioStore

_store: StudioStore | None = None


def get_store() -> StudioStore:
    global _store
    if _store is None:
        settings.ensure_dirs()
        _store = StudioStore(settings.data_dir / "studio.db")
    return _store


def create_app(db_path: Path | None = None) -> FastAPI:
    global _store
    settings.ensure_dirs()
    if db_path is not None:
        _store = StudioStore(db_path)
    elif _store is None:
        _store = StudioStore(settings.data_dir / "studio.db")

    app = FastAPI(
        title="PT Audio Assistant — Music Mixing Edition",
        version=__version__,
        description="Cross-platform Pro Tools 2026.11 assistant powered by PTSL, native DSP, and modular local AI.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register all API routers BEFORE static/SPA catch-all routes
    app.include_router(connection.router)
    app.include_router(ingest.router)
    app.include_router(revisions.router)
    app.include_router(deliverables.router)
    app.include_router(ai_tools.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__}

    dist_dir = settings.frontend_dist_dir
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and str(candidate).startswith(str(dist_dir.resolve())):
                return FileResponse(str(candidate))
            index_file = dist_dir / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
            return JSONResponse({"detail": "Frontend bundle not built"}, status_code=404)

    return app


app = create_app()
