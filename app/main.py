from fastapi import FastAPI, Request, Depends
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.db.session import engine
from app.db.base import Base
from app.api.v1.api import api_router
from app.api.deps import get_current_user
from app.schemas.user import UserRead

app = FastAPI(
    title="ASR Service Management System",
    description="A web-based system for managing speech-to-text requests.",
    version="0.1.0",
)

# Set up Jinja2 templates
templates = Jinja2Templates(directory="templates")


@app.on_event("startup")
async def on_startup():
    # Create tables if they don't exist (for dev; in prod use Alembic)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@app.get("/health", tags=["health"])
async def health_check():
    """Simple health check endpoint."""
    return {"status": "ok"}


@app.get("/dashboard", tags=["dashboard"])
async def dashboard(
    request: Request,
    current_user: UserRead = Depends(get_current_user)
):
    """Render the dashboard page."""
    return templates.TemplateResponse(
        "dashboard.html",
        {"request": request, "current_user": current_user}
    )


app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(api_router, prefix="/api/v1")