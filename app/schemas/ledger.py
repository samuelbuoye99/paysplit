from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    transaction_id: UUID
    account_code: str
    entry_type: str
    amount: int
    currency: str
    description: str | None
    created_at: datetime
