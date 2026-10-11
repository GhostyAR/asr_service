import time
from typing import Optional

from fastapi import Depends, HTTPException, status, Request, Response
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import RedisNotInitialized, RedisUnavailable
from app.core.security import decode_token
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_async_db
from app.schemas.user import UserRead
from app.services.cache import cache_user, get_cached_user
from app.services.rate_limiter import (
    RateLimitExceeded,
    RateLimitResult,
    check_rate_limit,
    fallback_check_rate_limit,
    limit_for,
)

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
    cached = await get_cached_user(user_id)
    if cached is not None:
        return cached
    repo = UserRepository(db)
    user = await repo.get(user_id)
    if user is None:
        raise credentials_exception
    await cache_user(user)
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
    cached = await get_cached_user(user_id)
    if cached is not None:
        return cached
    repo = UserRepository(db)
    user = await repo.get(user_id)
    if user is not None:
        await cache_user(user)
    return user


def _client_identity(request: Request) -> str:
    """Rate-limit identity for pre-auth routes.

    There is no reverse proxy (standing decision), so X-Forwarded-For is
    never trusted — the immediate peer is the client.
    """
    return request.client.host if request.client else "unknown"


async def _enforce(
    tier: str, identity: str, response: Response
) -> Optional[RateLimitResult]:
    """Run the limiter for one request; map outcomes to HTTP behavior."""
    try:
        try:
            rl_result = await check_rate_limit(tier, identity)
        except RedisNotInitialized:
            # Redis was never configured in this process (pre-lifespan or
            # test runs without the lifespan): no counters anywhere — fail
            # open exactly as before M4.
            return None
        except RedisUnavailable:
            # Degraded mode (M4): Redis is unreachable or the breaker is
            # open. Count in-process so limits still apply; the fallback's
            # results are flagged degraded.
            rl_result = await fallback_check_rate_limit(tier, identity)
    except RateLimitExceeded as exceeded:
        headers = {
            **exceeded.result.headers(),
            "Retry-After": str(exceeded.result.retry_after(time.time())),
        }
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers=headers,
        )
    for name, value in rl_result.headers().items():
        response.headers[name] = value
    return rl_result


def rate_limit(tier: str):
    """Build a per-route rate-limit dependency for ``tier``.

    auth-tier routes key on client IP and run pre-auth (no token exists
    yet); every other tier keys on the authenticated user via
    get_current_user, which FastAPI caches per request — the route's own
    dependency reuses it without a second DB lookup. Returns the
    RateLimitResult so routes that build raw Response objects can merge the
    headers; None means Redis was unavailable and the request passed.
    """
    limit_for(tier)  # typo'd tiers fail at import time, not per request

    if tier == "auth":

        async def dependency(
            request: Request, response: Response
        ) -> Optional[RateLimitResult]:
            return await _enforce(tier, _client_identity(request), response)

    else:

        async def dependency(
            request: Request,
            response: Response,
            current_user: UserRead = Depends(get_current_user),
        ) -> Optional[RateLimitResult]:
            return await _enforce(tier, str(current_user.id), response)

    return dependency
