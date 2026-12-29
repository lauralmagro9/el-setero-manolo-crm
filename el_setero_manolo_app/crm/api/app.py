"""FastAPI application factory.

Run with:  uvicorn --factory el_setero_manolo_app.crm.api.app:create_app --reload
"""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from ...config import settings
from ...db import get_engine
from ...logging_config import setup_logging
from ..services import errors
from .auth import bind_actor
from .routers import (
    agents, alerts, articles, communications, companies, company_facts, contacts, dashboard, delivery_notes, geocoding, interactions, invoices,
    note_agent, order_drafts, orders, pipeline, products, tasks, voice_memos, voice_notes,
)

logger = logging.getLogger(__name__)

ERROR_STATUS = {
    errors.NotFoundError: 404,
    errors.ConflictError: 409,
    errors.InvalidReferenceError: 422,
    errors.ConfigurationError: 503,
}


class SPAStaticFiles(StaticFiles):
    """Serve the built frontend; unknown paths return index.html so client-side routes work.

    Files under /assets carry a hash of their content in the name: browsers keep them forever, and a missing
    one (of an earlier version) is a 404, never the index. Everything else is checked for changes on each visit.
    """

    async def get_response(self, path: str, scope):
        """Return the file, or index.html when it does not exist."""
        is_asset = scope["path"].startswith("/assets/")
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or is_asset:
                raise
            response = await super().get_response("index.html", scope)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if is_asset else "no-cache"
        return response


def create_app(engine: Engine | None = None) -> FastAPI:
    """Build the application: /api routers (all authenticated), /health and the optional frontend."""
    setup_logging()
    app = FastAPI(title=settings.api.title)
    app.state.engine = engine or get_engine()

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    if settings.api.cors_origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=settings.api.cors_origins,
            allow_methods=["*"], allow_headers=["*"],
        )

    @app.exception_handler(errors.ServiceError)
    async def service_error_handler(request: Request, exc: errors.ServiceError) -> JSONResponse:
        """Turn business-logic errors into HTTP responses."""
        code = next((c for cls, c in ERROR_STATUS.items() if isinstance(exc, cls)), 400)
        logger.warning("%s %s -> %s: %s", request.method, request.url.path, code, exc)
        return JSONResponse({"detail": str(exc)}, status_code=code)

    api = APIRouter(prefix="/api", dependencies=[Depends(bind_actor)])
    for module in (
        companies, contacts, interactions, dashboard, invoices, delivery_notes, products, voice_notes, geocoding, alerts, agents,
        orders, order_drafts, voice_memos, articles, pipeline, note_agent, tasks, company_facts, communications,
    ):
        api.include_router(module.router)
    app.include_router(api)

    @app.get("/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        """Liveness probe."""
        return {"status": "ok"}

    static_dir = Path(settings.api.static_dir) if settings.api.static_dir else None
    if static_dir and static_dir.is_dir():
        app.mount("/", SPAStaticFiles(directory=static_dir, html=True), name="frontend")
        logger.info("Serving the frontend from %s", static_dir)
    logger.info("Application ready: %s", settings.api.title)
    return app
