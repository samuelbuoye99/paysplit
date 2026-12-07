import json

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog

# Keys that must never be written to the audit log.
_FORBIDDEN = {"password", "token", "bvn", "nin", "secret", "otp"}


def audit(
    db: Session,
    action: str,
    *,
    user_id=None,
    entity_type: str | None = None,
    entity_id=None,
    request: Request | None = None,
    **details
) -> None:
    safe = {
        key: value
        for key, value in details.items()
        if key.lower() not in _FORBIDDEN
    }

    ip = None
    if request is not None and request.client:
        ip = request.client.host

    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            ip_address=ip,
            details=json.dumps(safe, default=str) if safe else None
        )
    )
