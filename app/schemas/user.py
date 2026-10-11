"""
Pydantic schemas for user authentication and representation.
"""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, UUID4


class UserBase(BaseModel):
    """Base schema for user data."""
    email: EmailStr = Field(
        ..., description="The user's email address, used for login."
    )


class UserCreate(UserBase):
    """Schema for creating a new user (registration request)."""
    password: str = Field(
        ..., min_length=8,
        description="The user's password (minimum 8 characters)."
    )


class UserRead(UserBase):
    """Schema for reading user data (response model)."""
    id: UUID4 = Field(..., description="Unique identifier for the user.")
    is_active: bool = Field(..., description="Whether the user account is active.")
    created_at: datetime = Field(..., description="Timestamp of account creation.")

    @property
    def is_authenticated(self) -> bool:
        """Whether this user is authenticated (always True for UserRead instances)."""
        return True

    class Config:
        from_attributes = True


class PasswordChange(BaseModel):
    """Request body for changing the current user's password."""
    current_password: str = Field(
        ..., description="The user's current password, for confirmation."
    )
    new_password: str = Field(
        ..., min_length=8,
        description="The new password (minimum 8 characters)."
    )


class Token(BaseModel):
    """Schema for authentication token response."""
    access_token: str = Field(
        ..., description="JWT access token for authenticated requests."
    )
    token_type: str = Field(
        ..., description="Token type (typically 'bearer')."
    )

    class Config:
        from_attributes = True
