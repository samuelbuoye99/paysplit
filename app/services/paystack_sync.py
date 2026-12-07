"""Synchronous Paystack client for the money engine (transfers, recipients).

The existing async PaystackClient is still used for virtual accounts.
Tests replace `get_paystack` with a fake client.
"""
import httpx

from app.config import settings
from app.services.paystack_client import PaystackAPIError


class PaystackSyncClient:
    BASE_URL = "https://api.paystack.co"

    def _request(self, method, endpoint, *, json_data=None, params=None):
        headers = {
            "Authorization": (
                f"Bearer {settings.paystack_secret_key.get_secret_value()}"
            ),
            "Content-Type": "application/json"
        }

        try:
            response = httpx.request(
                method,
                f"{self.BASE_URL}{endpoint}",
                headers=headers,
                json=json_data,
                params=params,
                timeout=30.0
            )
        except httpx.RequestError as error:
            # Ambiguous: we do not know whether Paystack received it.
            raise PaystackAPIError("Could not connect to Paystack") from error

        try:
            result = response.json()
        except ValueError as error:
            raise PaystackAPIError(
                "Paystack returned an invalid response",
                status_code=response.status_code
            ) from error

        if response.is_error or result.get("status") is not True:
            raise PaystackAPIError(
                result.get("message", "Paystack request failed"),
                status_code=response.status_code
            )

        return result.get("data")

    def list_banks(self):
        return self._request(
            "GET",
            "/bank",
            params={"country": "nigeria", "currency": "NGN", "perPage": 100}
        )

    def resolve_account(self, account_number: str, bank_code: str, db=None):
        return self._request(
            "GET",
            "/bank/resolve",
            params={"account_number": account_number, "bank_code": bank_code}
        )

    def create_recipient(
        self, name: str, account_number: str, bank_code: str, db=None
    ):
        return self._request(
            "POST",
            "/transferrecipient",
            json_data={
                "type": "nuban",
                "name": name,
                "account_number": account_number,
                "bank_code": bank_code,
                "currency": "NGN"
            }
        )

    def initiate_transfer(
        self,
        *,
        amount: int,
        recipient_code: str,
        reference: str,
        reason: str,
        db=None
    ):
        return self._request(
            "POST",
            "/transfer",
            json_data={
                "source": "balance",
                "amount": amount,
                "recipient": recipient_code,
                "reference": reference,
                "reason": reason[:100],
                "currency": "NGN"
            }
        )

    def verify_transfer(self, reference: str, db=None):
        return self._request("GET", f"/transfer/verify/{reference}")


def get_paystack():
    """The single switch for the money engine's payments client.

    Tests monkeypatch this function, so every caller must resolve the client
    through it rather than constructing one directly.
    """
    if settings.payments_provider.lower() == "mock":
        from app.services.mock_payment_provider import MockPaystackClient

        return MockPaystackClient()

    return PaystackSyncClient()
