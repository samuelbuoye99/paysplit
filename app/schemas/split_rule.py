from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SplitRuleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)

    allocation_type: Literal["fixed", "percentage"]

    # Fixed amount in kobo or percentage in basis points.
    amount: int = Field(gt=0)

    priority: int = Field(default=1, ge=1)

    beneficiary_id: UUID | None = None
    savings_id: UUID | None = None

    @model_validator(mode="after")
    def validate_allocation(self):
        # Exactly one destination must be selected.
        if (self.beneficiary_id is None) == (self.savings_id is None):
            raise ValueError(
                "Select exactly one beneficiary or savings goal"
            )

        if self.allocation_type == "percentage" and self.amount > 10000:
            raise ValueError(
                "Percentage cannot exceed 100%"
            )

        return self


class SplitRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    allocation_type: Literal["fixed", "percentage"] | None = None
    amount: int | None = Field(default=None, gt=0)
    priority: int | None = Field(default=None, ge=1)
    is_active: bool | None = None


class SplitRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    allocation_type: str
    amount: int
    priority: int
    beneficiary_id: UUID | None
    savings_id: UUID | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
