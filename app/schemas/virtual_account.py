from typing import Literal

from pydantic import BaseModel, Field, ConfigDict


class VirtualAccountRequest(BaseModel):
    phone_number: str = Field(
        min_length=10,
        max_length=20
    )

    bvn: str = Field(
        min_length=11,
        max_length=11,
        pattern=r"^\d{11}$"
    )

    account_number: str = Field(
        min_length=10,
        max_length=10,
        pattern=r"^\d{10}$"
    )

    bank_code: str = Field(
        min_length=3,
        max_length=10
    )

    preferred_bank: str = Field(
        min_length=2,
        max_length=50
    )

    consent: Literal[True]


class VirtualAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    account_number: str | None
    account_name: str | None
    bank_name: str | None
    provider: str
    identification_status: str
    account_status: str
    consent_at: object | None
    consent_version: str | None
    is_active: bool
