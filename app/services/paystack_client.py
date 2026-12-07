from typing import Any

import httpx

from app.config import settings


class PaystackAPIError(Exception):

    def __init__(
        self,
        message: str,
        status_code: int | None = None
    ):
        super().__init__(message)
        self.status_code = status_code


class PaystackClient:

    BASE_URL = "https://api.paystack.co"

    def __init__(self):
        self.secret_key = (
            settings.paystack_secret_key.get_secret_value()
        )

    async def request(
        self,
        method: str,
        endpoint: str,
        *,
        json_data: dict | None = None,
        params: dict | None = None
    ) -> Any:

        headers = {
            "Authorization": f"Bearer {self.secret_key}",
            "Content-Type": "application/json"
        }

        try:
            async with httpx.AsyncClient(
                base_url=self.BASE_URL,
                timeout=30.0
            ) as client:

                response = await client.request(
                    method=method,
                    url=endpoint,
                    headers=headers,
                    json=json_data,
                    params=params
                )

        except httpx.RequestError as error:
            raise PaystackAPIError(
                "Could not connect to Paystack"
            ) from error

        try:
            result = response.json()

        except ValueError as error:
            raise PaystackAPIError(
                "Paystack returned an invalid response",
                status_code=response.status_code
            ) from error

        if (
            response.is_error
            or result.get("status") is not True
        ):
            raise PaystackAPIError(
                result.get(
                    "message",
                    "Paystack API request failed"
                ),
                status_code=response.status_code
            )

        return result.get("data", {})
