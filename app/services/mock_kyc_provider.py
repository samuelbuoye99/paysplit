"""Offline stand-in for the ByteID identity provider.

Enabled only when ``KYC_PROVIDER=mock``. It speaks the exact same request
shapes as :class:`app.services.bytid_client.BytidClient`, so the KYC
pipeline (state machine, notifications, tiering) is exercised for real;
only the network hop is simulated.

Deterministic rules (documented in docs/SANDBOX_SIMULATION.md):

* any 11-digit NIN/BVN is ``verified`` and every field matches;
* an id number of all zeroes (``00000000000``) is ``not_found``, which
  drives the failure path (tier stays 0, no payouts);
* liveness sessions always pass, with a usable frame for face matching;
* face match always returns ``matched``.

This lets reviewers, CI and the demo script run the whole product with no
provider account, while ``PAYMENTS_PROVIDER``/``KYC_PROVIDER=bytid`` keep
the real integration switchable.
"""
import uuid
from datetime import UTC, datetime, timedelta

from app.config import settings
from app.services.bytid_client import BytidAPIError

_ALWAYS_FAIL = "00000000000"


def _matches(first_name: str, last_name: str) -> dict:
    return {
        "first_name": True,
        "last_name": True,
        "date_of_birth": True,
    }


class MockBytidClient:
    """Same interface as BytidClient, no network."""

    BASE_URL = "mock://bytid"

    async def request(
        self,
        method: str,
        endpoint: str,
        *,
        json_data: dict | None = None,
        params: dict | None = None
    ) -> dict:
        data = json_data or {}

        if endpoint in ("/identity/nin", "/identity/bvn"):
            id_number = str(data.get("id_number") or "")

            if id_number == _ALWAYS_FAIL:
                return {
                    "status": "not_found",
                    "reference": data.get("reference"),
                    "id_number": id_number,
                    "field_matches": _matches(
                        data.get("first_name", ""), data.get("last_name", "")
                    )
                }

            return {
                "status": "verified",
                "reference": data.get("reference"),
                # Masked, as the real provider does. Never a full id number.
                "id_number": f"*******{id_number[-4:]}",
                "field_matches": _matches(
                    data.get("first_name", ""), data.get("last_name", "")
                )
            }

        if endpoint == "/liveness/sessions":
            session_id = f"mock-live-{uuid.uuid4().hex[:16]}"

            return {
                "id": session_id,
                "url": (
                    f"{settings.app_base_url.rstrip('/')}"
                    f"/mock-liveness/{session_id}"
                ),
                "expires_at": (
                    datetime.now(UTC) + timedelta(minutes=30)
                ).isoformat()
            }

        if method == "GET" and endpoint.startswith("/liveness/sessions/"):
            return {
                "id": endpoint.rsplit("/", 1)[-1],
                "status": "passed",
                "live": True,
                "usable_for_face_match": True,
                "score": 0.99
            }

        if endpoint == "/identity/bvn/face-match":
            return {
                "status": "verified",
                "reference": data.get("reference"),
                "face_match": {"status": "matched", "score": 0.98},
                "field_matches": _matches(
                    data.get("first_name", ""), data.get("last_name", "")
                )
            }

        raise BytidAPIError(
            f"Mock provider does not implement {method} {endpoint}"
        )


def get_kyc_client():
    """Return the configured identity provider client."""
    if settings.kyc_provider.lower() == "mock":
        return MockBytidClient()

    from app.services.bytid_client import BytidClient

    return BytidClient()
