"""RakshaGrid hub. Run from the backend folder:  python -m uvicorn app.main:app --port 8000"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import autoassign, replies
from .api.autoassign import router as autoassign_router
from .api.dispatch import router as dispatch_router
from .api.risk import router as risk_router
from .api.routes import router
from .api.simulation import router as simulation_router
from .api.triage import router as triage_router
from .config import Settings, load_settings
from .db.database import connect, init_schema, set_config
from .db.seed import seed_if_empty, sync_real_phones, sync_seed_vulnerabilities


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = connect(settings.db_path)
        try:
            init_schema(conn)
            seed_if_empty(conn, settings)
            sync_real_phones(conn, settings)
            sync_seed_vulnerabilities(conn, settings)
            autoassign.new_episode(conn)         # a restart is a fresh run: no stale countdowns or old events
            # local.json is the boss at every start: edit the line, restart, done.
            # The dashboard button still flips it for the running session only.
            set_config(conn, "sms_backend", settings.sms_backend)
        finally:
            conn.close()
        yield

    app = FastAPI(title="RakshaGrid hub", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(router)
    app.include_router(triage_router)
    app.include_router(dispatch_router)
    app.include_router(autoassign_router)
    app.include_router(risk_router)
    app.include_router(simulation_router)
    replies.install()                       # incoming messages now update the registry and the ranking

    if settings.web_dir.exists():
        app.mount("/web", StaticFiles(directory=settings.web_dir, html=True), name="web")

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/coordinator")

    @app.get("/coordinator", include_in_schema=False)
    def coordinator_page():
        return FileResponse(settings.web_dir / "app" / "index.html")

    return app


app = create_app()
