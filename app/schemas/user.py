from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, UUID4


class UserBase(BaseModel):
    email: EmailStr


class UserCreate(UserBase):
    password: str = Field(..., min_length=8)


class UserRead(UserBase):
    id: UUID4
    is_active: bool
    created_at: datetime

    @property
    def is_authenticated(self) -> bool:
        """Whether this user is authenticated (always True for UserRead instances)."""
        return True

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str

    class Config:
        from_attributes = True