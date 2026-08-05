from fastapi import FastAPI
from app.core.config import settings
from app.db.session import engine
from app.db.base import Base
from app.api.v1.api import api_router

app = FastAPI(
    title="ASR Service Management System",
    description="A web-based system for managing speech-to-text requests.",
    version="0.1.0",
)


@app.on_event("startup")
async def on_startup():
    # Create tables if they don't exist (for dev; in prod use Alembic)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@app.get("/health", tags=["health"])
async def health_check():
    """Simple health check endpoint."""
    return {"status": "ok"}


app.include_router(api_router, prefix="/api/v1")