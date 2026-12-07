from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    transaction_type: str
    amount: int
    currency: str
    status: str
    reference: str
    description: str | None
    beneficiary_id: UUID | None
    savings_id: UUID | None
    created_at: datetime
    updated_at: datetime
