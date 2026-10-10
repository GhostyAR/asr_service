from fastapi import APIRouter, Depends, HTTPException, status, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password, get_password_hash, create_access_token
from app.core.config import settings
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_async_db
from app.schemas.user import UserCreate, UserRead, Token
from app.api.deps import get_current_user, rate_limit

router = APIRouter()


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("auth"))],
)
async def register(
    user_in: UserCreate,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Create a new user.
    """
    repo = UserRepository(db)
    user = await repo.get_by_email(user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )
    hashed_password = get_password_hash(user_in.password)
    user = await repo.create(user_in, hashed_password)
    return user


@router.post(
    "/login",
    response_model=Token,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("auth"))],
)
async def login(
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_async_db),
):
    """
    OAuth2 compatible token login, get an access token for future requests.
    Sets the token as an httpOnly cookie for browser-based navigation.
    """
    repo = UserRepository(db)
    user = await repo.get_by_email(form_data.username)
    if not user:
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    if not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    access_token = create_access_token(data={"sub": str(user.id)})
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        secure=False,
    )
    return {"access_token": access_token, "token_type": "bearer"}


@router.get(
    "/me",
    response_model=UserRead,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("read"))],
)
async def read_current_user(
    current_user: UserRead = Depends(get_current_user),
):
    """
    Get current user.
    """
    return current_user