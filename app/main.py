import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.redis import init_redis, close_redis
from app.db.session import engine
from app.db.base import Base
from app.api.v1.api import api_router
from app.api.deps import get_current_user_for_template
from app.schemas.user import UserRead
from app.services import storage

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Configure logging, create tables, sweep stale staging files, open Redis."""
    configure_logging(debug=settings.DEBUG)
    # Create tables if they don't exist (for dev; in prod use Alembic)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Remove temp files orphaned by hard kills (SIGKILL/OOM) — safe at startup
    # because nothing is in flight yet.
    storage.sweep_staging_dir()
    # Redis is best-effort at boot: log the outcome, never block startup
    # (the circuit breaker added in M2 formalizes degraded operation).
    client = await init_redis()
    try:
        await client.ping()
        logger.info("Redis connected at startup")
    except Exception as e:  # noqa: BLE001 — any connect/classified error counts
        logger.warning(f"Redis unreachable at startup, continuing without it: {e}")
    yield
    await close_redis()


app = FastAPI(
    title="ASR Service Management System",
    description="A web-based system for managing speech-to-text requests.",
    version="0.1.0",
    lifespan=lifespan,
)

# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")

# Set up Jinja2 templates
templates = Jinja2Templates(directory="templates")
# Provide a no-op get_flashed_messages so base.html (which uses Flask's
# flash pattern) renders without error under FastAPI/Jinja2.
templates.env.globals["get_flashed_messages"] = lambda: []


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Return JSON error responses for HTTPException.

    Args:
        request: The incoming request.
        exc: The HTTPException that was raised.

    Returns:
        A JSON response with a ``detail`` field.
    """
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Log unhandled exceptions and return a generic 500 response.

    Args:
        request: The incoming request.
        exc: The unhandled exception.

    Returns:
        A JSON response with a generic ``detail`` field.
    """
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


@app.get("/", tags=["root"])
async def index(request: Request):
    """Render the landing page."""
    return templates.TemplateResponse("index.html", {"request": request, "current_user": None})


@app.get("/login", tags=["auth"])
async def login_page(request: Request):
    """Render the login page."""
    return templates.TemplateResponse("auth/login.html", {"request": request, "current_user": None})


@app.get("/register", tags=["auth"])
async def register_page(request: Request):
    """Render the register page."""
    return templates.TemplateResponse("auth/register.html", {"request": request, "current_user": None})


@app.get("/logout", tags=["auth"])
async def logout(request: Request):
    """Log out the current user by clearing the auth cookie and localStorage, then redirect."""
    response = HTMLResponse(
        content="<script>localStorage.removeItem('access_token'); window.location.href='/login';</script>"
    )
    response.delete_cookie(key="access_token", httponly=True, samesite="lax")
    return response


@app.get("/health", tags=["health"])
async def health_check():
    """Simple health check endpoint."""
    return {"status": "ok"}


@app.get("/dashboard", tags=["dashboard"])
async def dashboard(
    request: Request,
    current_user: Optional[UserRead] = Depends(get_current_user_for_template)
):
    """Render the dashboard page.

    Requires authentication; redirects to ``/login`` with 303 when no valid
    token is present instead of returning a JSON 401 error.
    """
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    return templates.TemplateResponse(
        "dashboard.html",
        {"request": request, "current_user": current_user}
    )


app.include_router(api_router, prefix="/api/v1")