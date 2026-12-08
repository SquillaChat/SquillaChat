"""SquillaChat Starlette application."""

from __future__ import annotations

import asyncio
import logging
import pathlib

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..auth import TokenAuthMiddleware, login_get, login_post
from ..config import SETTINGS
from ..db import init_db
from ..routes import routes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("squillachat")

STATIC_DIR = pathlib.Path(__file__).parent / "gateway" / "static"
DIST_DIR = STATIC_DIR / "dist"


async def index(request):
    index_file = DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return Response(
        "<h1>SquillaChat</h1><p>WebUI build not found. Run <code>npm run build</code> in opensquilla-webui.</p>",
        media_type="text/html",
    )


async def healthz(request):
    return JSONResponse({"status": "ok"})


def build_app() -> Starlette:
    app_routes = list(routes)
    if DIST_DIR.exists():
        app_routes.append(Mount("/static/dist", StaticFiles(directory=str(DIST_DIR)), name="dist"))
    app_routes += [
        Route("/", index, methods=["GET"]),
        Route("/healthz", healthz, methods=["GET"]),
        Route("/login", login_get, methods=["GET"]),
        Route("/login", login_post, methods=["POST"]),
    ]
    app = Starlette(
        routes=app_routes,
        middleware=[Middleware(TokenAuthMiddleware)],
        lifespan=_lifespan,
    )
    return app


async def _lifespan(app):
    from ..probe_service import ProbeService
    from ..routes import probe_service
    from ..scheduler import setup_scheduler, start_scheduler, scheduler

    await init_db()
    app.state.probe_service = probe_service
    setup_scheduler(probe_service)
    start_scheduler()
    log.info("SquillaChat started: data_dir=%s db=%s", SETTINGS.data_dir, SETTINGS.db_path)
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="SquillaChat gateway")
    parser.add_argument("--host", default=SETTINGS.host)
    parser.add_argument("--port", type=int, default=SETTINGS.port)
    args = parser.parse_args()
    app = build_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
