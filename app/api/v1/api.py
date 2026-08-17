from fastapi import APIRouter

from app.api.v1.endpoints import auth, uploads, requests

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(uploads.router, prefix="/uploads", tags=["uploads"])
api_router.include_router(requests.router, prefix="/requests", tags=["requests"])