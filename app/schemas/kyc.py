from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

KYCStatus = Literal[
    "pending",
    "in_progress",
    "verified",
    "failed",
    "requires_review"
]


class KYCResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nin_status: KYCStatus
    bvn_status: KYCStatus
    liveness_status: KYCStatus
    face_match_status: KYCStatus
    overall_status: KYCStatus

    provider: str | None

    created_at: datetime
    updated_at: datetime


class NINVerificationRequest(BaseModel):
    nin: str = Field(
        min_length=11,
        max_length=11,
        pattern=r"^\d{11}$"
    )

    first_name: str = Field(min_length=2, max_length=100)
    last_name: str = Field(min_length=2, max_length=100)

    dob: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$"
    )


class BVNVerificationRequest(BaseModel):
    bvn: str = Field(
        min_length=11,
        max_length=11,
        pattern=r"^\d{11}$"
    )

    first_name: str = Field(min_length=2, max_length=100)
    last_name: str = Field(min_length=2, max_length=100)

    dob: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$"
    )

class BVNFaceMatchRequest(BaseModel):
    bvn: str = Field(
        min_length=11,
        max_length=11,
        pattern=r"^\d{11}$"
    )

    first_name: str = Field(
        min_length=2,
        max_length=100
    )

    last_name: str = Field(
        min_length=2,
        max_length=100
    )

    dob: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$"
    )
