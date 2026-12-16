"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .api.deps import invalid_detail
from .config import BACKUPS_TO_KEEP, LOCALES_DIR, STATIC_DIR, DataPaths, default_data_paths
from .db import database
from .security import LocalOnlyMiddleware

log = logging.getLogger(__name__)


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
        log.info("Data folder: %s", paths.root)
        conn = database.connect(paths.database)
        try:
            schema = database.migrate(conn)
            log.info("Database ready (schema version %d)", schema)
            # A damaged file or a broken reference is reported, not repaired:
            # the backups folder has the copies taken on earlier starts.
            problems = database.check_integrity(conn)
        finally:
            conn.close()
        app.state.integrity_problems = problems
        for problem in problems:
            log.error("Database integrity problem: %s (backups are in %s)", problem, paths.backups)
        yield

    app = FastAPI(title="FreeMyWallet", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.state.paths = paths
    app.state.integrity_problems = []
    # Outermost layer: refuses foreign hosts, cross-site writes and huge
    # bodies before anything else runs, and adds the security headers.
    app.add_middleware(LocalOnlyMiddleware)
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        # Same shape as the app's own input errors, so the UI can translate them.
        issues = [_issue_from_pydantic(e) for e in error.errors()]
        message = "; ".join(f"{i['field']}: {e.get('msg', '')}" for i, e in zip(issues, error.errors(), strict=True))
        return JSONResponse(status_code=422, content={"detail": invalid_detail(issues, message)})

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
        # A bug, not bad input. The request's transaction is already undone;
        # the traceback goes to the log (the console window), and the page gets
        # a code it can translate instead of a bare "Internal Server Error".
        log.exception("Unexpected error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": {"code": "internal", "message": "unexpected error"}})

    app.mount("/locales", StaticFiles(directory=LOCALES_DIR), name="locales")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


# Pydantic error types mapped to the app's issue codes; anything else is "invalid_value".
_PYDANTIC_CODES = {
    "missing": "required",
    "int_type": "not_integer",
    "int_parsing": "not_integer",
    "int_from_float": "not_integer",
    "string_type": "not_text",
    "bool_type": "not_bool",
    "bool_parsing": "not_bool",
    "dict_type": "not_object",
    "model_type": "not_object",
    "list_type": "not_list",
    "string_too_short": "empty",
}


def _issue_from_pydantic(error: dict) -> dict:
    # The location starts with "body" / "query"; the rest is the field path.
    loc = [str(part) for part in error.get("loc", ())[1:]]
    field = ".".join(loc) or "body"
    kind, ctx = error.get("type", ""), error.get("ctx") or {}
    if kind == "greater_than_equal":
        return {"code": "too_small", "field": field, "minimum": ctx.get("ge")}
    if kind == "less_than_equal":
        return {"code": "too_large", "field": field, "maximum": ctx.get("le")}
    if kind == "string_too_long":
        return {"code": "too_long", "field": field, "maximum": ctx.get("max_length")}
    return {"code": _PYDANTIC_CODES.get(kind, "invalid_value"), "field": field}
