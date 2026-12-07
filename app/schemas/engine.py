from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Page(BaseModel):
    items: list
    total: int
    page: int
    page_size: int


class SplitRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    cycle_key: str
    trigger: str
    status: str
    total_amount: int
    allocated_amount: int
    retained_amount: int
    notes: str | None
    created_at: datetime


class ManualSplitRequest(BaseModel):
    # Optional: split only part of the collection balance (kobo).
    amount: int | None = Field(default=None, gt=0)


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_type: str
    title: str
    message: str
    is_read: bool
    created_at: datetime


class PasswordForgot(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class PasswordReset(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=8, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str
