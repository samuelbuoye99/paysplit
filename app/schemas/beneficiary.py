from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BeneficiaryCreate(BaseModel):
    """The account name is looked up from the bank, not trusted from input."""

    account_number: str = Field(
        min_length=10,
        max_length=10,
        pattern=r"^\d{10}$"
    )

    bank_code: str = Field(min_length=3, max_length=20)


class BeneficiaryUpdate(BaseModel):
    is_active: bool


class BeneficiaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_name: str
    account_number: str
    bank_name: str
    bank_code: str
    is_verified: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
