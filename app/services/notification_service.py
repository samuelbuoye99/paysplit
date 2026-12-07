from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.user import User
from app.services.email_service import send_email


def notify(
    db: Session,
    user: User,
    event_type: str,
    title: str,
    message: str,
    *,
    email: bool = True
) -> None:
    """Store an in-app notification and queue an email.

    Emails are only sent after the surrounding DB transaction commits
    (see flush_outbox), so a rolled-back action never sends an email.
    """
    db.add(
        Notification(
            user_id=user.id,
            event_type=event_type,
            title=title,
            message=message[:500]
        )
    )

    if email:
        db.info.setdefault("outbox", []).append(
            (user.email, title, f"Hi {user.first_name},\n\n{message}\n\n- PaySplit")
        )


def flush_outbox(db: Session) -> None:
    """Call right after a successful commit."""
    outbox = db.info.pop("outbox", [])

    for to, subject, body in outbox:
        send_email(to, subject, body)


def clear_outbox(db: Session) -> None:
    """Call after a rollback."""
    db.info.pop("outbox", None)
