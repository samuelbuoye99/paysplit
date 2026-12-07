from typing import Any

import httpx

from app.config import settings


class BytidAPIError(Exception):
    def __init__(
        self,
        message: str,
        code: str | None = None,
        status_code: int | None = None
    ):
        super().__init__(message)

        self.code = code
        self.status_code = status_code


class BytidClient:
    BASE_URL = "https://api.bytid.com/v1"

    def __init__(self):
        # Only constructed when KYC_PROVIDER=bytid, where startup validation
        # guarantees the key is present.
        self.api_key = (
            settings.bytid_api_key.get_secret_value()
            if settings.bytid_api_key is not None
            else ""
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
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        try:
            async with httpx.AsyncClient(
                base_url=self.BASE_URL,
                timeout=20.0
            ) as client:

                response = await client.request(
                    method=method,
                    url=endpoint,
                    headers=headers,
                    json=json_data,
                    params=params
                )

        except httpx.RequestError as error:
            raise BytidAPIError(
                "Could not connect to Bytid"
            ) from error

        try:
            result = response.json()
        except ValueError as error:
            raise BytidAPIError(
                "Bytid returned an invalid response"
            ) from error

        if response.is_error or result.get("success") is not True:
            error = result.get("error") or {}

            message = error.get(
                "message",
                "Bytid API request failed"
            )

            raise BytidAPIError(
                message,
                code=error.get("code"),
                status_code=response.status_code
            )

        return result.get("data", {})
