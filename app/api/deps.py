from typing import Optional

from fastapi import Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_token
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_async_db
from app.schemas.user import UserRead

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def get_token_from_request(request: Request) -> Optional[str]:
    """Extract the access token from the Authorization header or access_token cookie.

    Checks the Bearer token in the Authorization header first, then falls back
    to the ``access_token`` cookie.  Returns ``None`` when no token is found.
    """
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:]
    return request.cookies.get("access_token")


async def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_async_db),
) -> UserRead:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    # Accept token from Authorization header or auth cookie
    token = token or request.cookies.get("access_token")
    if token is None:
        raise credentials_exception
    try:
        payload = decode_token(token)
        if payload is None:
            raise credentials_exception
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    repo = UserRepository(db)
    user = await repo.get(user_id)
    if user is None:
        raise credentials_exception
    return user


async def get_current_user_for_template(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
) -> Optional[UserRead]:
    """Authenticate the user for HTML template routes.

    Like ``get_current_user`` but returns ``None`` instead of raising
    ``HTTPException(401)`` when authentication fails.  This allows template
    routes to redirect to the login page instead of returning a JSON 401 error.
    """
    token = get_token_from_request(request)
    if token is None:
        return None
    payload = decode_token(token)
    if payload is None:
        return None
    user_id = payload.get("sub")
    if user_id is None:
        return None
    repo = UserRepository(db)
    user = await repo.get(user_id)
    return user
