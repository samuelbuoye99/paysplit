import logging

import httpx

from app.config import settings

logger = logging.getLogger("paysplit.email")


def send_email(to: str, subject: str, body: str) -> bool:
    """Send a transactional email through Resend.

    Never raises: a failed email must not break a money flow.
    With no RESEND_API_KEY the email is only logged (development).
    """
    if settings.resend_api_key is None:
        logger.info("EMAIL (not sent, no provider key) to=%s subject=%s", to, subject)

        if settings.environment == "development":
            logger.info("EMAIL BODY (development only):\n%s", body)

        return False

    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": (
                    f"Bearer {settings.resend_api_key.get_secret_value()}"
                )
            },
            json={
                "from": settings.mail_from,
                "to": [to],
                "subject": subject,
                "text": body
            },
            timeout=10.0
        )
        response.raise_for_status()
        return True

    except Exception:
        logger.exception("Email delivery failed")
        return False
