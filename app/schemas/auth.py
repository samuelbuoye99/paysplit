from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, ConfigDict


# Data required when registering a new user
class UserRegister(BaseModel):
    first_name: str = Field(min_length=2, max_length=100)
    last_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone_number: str | None = Field(
        default=None,
        min_length=7,
        max_length=20
    )


# Data required when logging in
class UserLogin(BaseModel):
    email: EmailStr
    password: str


# Information returned about a user
class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    first_name: str
    last_name: str
    email: EmailStr
    phone_number: str | None
    is_active: bool
    is_verified: bool


# Response returned after successful registration or login
class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    user: UserResponse
