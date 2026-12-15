"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .config import BACKUPS_TO_KEEP, LOCALES_DIR, STATIC_DIR, DataPaths, default_data_paths
from .db import database

log = logging.getLogger("freemywallet")


def create_app(paths: DataPaths | None = None, *, backup_on_start: bool = True) -> FastAPI:
    paths = paths or default_data_paths()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        paths.ensure()
        if backup_on_start:
            # Back up before migrating, so a failed migration can be undone.
            backup = database.backup_database(paths.database, paths.backups, keep=BACKUPS_TO_KEEP)
            if backup:
                log.info("Backup saved to %s", backup)
        conn = database.connect(paths.database)
        try:
            database.migrate(conn)
        finally:
            conn.close()
        yield

    app = FastAPI(title="FreeMyWallet", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.state.paths = paths
    app.include_router(router)
    app.mount("/locales", StaticFiles(directory=LOCALES_DIR), name="locales")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app
