import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import auth, database, games
from .settings import get_settings

COMMON_CSP = "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
PORTAL_CSP = COMMON_CSP + "; img-src 'self' data:; frame-src 'self'"
GAME_CSP = COMMON_CSP + (
    "; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob:"
    "; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:"
    "; worker-src 'self' blob:; connect-src 'self' blob: data:; media-src 'self' blob: data:"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = database.connect(get_settings().database_url.get_secret_value())
    app.state.pool = pool
    app.state.on_render = os.getenv("RENDER", "").lower() == "true"
    try:
        await run_in_threadpool(database.initialize, pool)
        maintenance = asyncio.create_task(database.maintain(pool))
        try:
            yield
        finally:
            maintenance.cancel()
            with suppress(asyncio.CancelledError):
                await maintenance
    finally:
        await run_in_threadpool(pool.close)


app = FastAPI(
    title="Vio Games", lifespan=lifespan, docs_url=None, redoc_url=None,
    openapi_url=None, redirect_slashes=False,
)
app.include_router(auth.router)
app.include_router(games.router)
app.mount("/ui", StaticFiles(directory=games.ROOT / "public"), name="ui")


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if not path.startswith("/ui/"):
        response.headers["Cache-Control"] = "private, no-store"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Content-Security-Policy"] = GAME_CSP if path.startswith("/games/") else PORTAL_CSP
    return response


@app.get("/healthz", include_in_schema=False)
def health(request: Request):
    try:
        with request.app.state.pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except database.DB_ERRORS:
        raise HTTPException(503, "База данных недоступна.") from None
    return {"ok": True}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(games.ROOT / "app" / "index.html", media_type="text/html")
