from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SavingsCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)

    target_amount: int = Field(gt=0)

    target_date: date | None = None


class SavingsUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    target_amount: int | None = Field(default=None, gt=0)
    target_date: date | None = None


class SavingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    target_amount: int
    current_amount: int
    target_date: date | None
    status: str
    created_at: datetime
    updated_at: datetime


class WithdrawalCreate(BaseModel):
    """Withdraw the user's own money to a saved bank account."""

    amount: int = Field(gt=0, description="Amount in kobo")

    destination_beneficiary_id: UUID = Field(
        description="A saved beneficiary holding the destination bank account"
    )

    savings_id: UUID | None = Field(
        default=None,
        description="Withdraw from this savings goal. Omit to withdraw the "
                    "retained (available) balance."
    )
