from __future__ import annotations

from typing import Any

import httpx


class LineAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"LINE API error ({status_code}): {message}")
        self.status_code = status_code
        self.message = message


class LineClient:
    def __init__(
        self,
        access_token: str,
        base_url: str = "https://api.line.me",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._access_token = access_token
        self._base_url = base_url.rstrip("/")
        self._client = http_client or httpx.AsyncClient(timeout=10.0)
        self._owns_client = http_client is None

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._access_token}"}

    async def get_profile(self, user_id: str) -> dict[str, Any]:
        response = await self._client.get(
            f"{self._base_url}/v2/bot/profile/{user_id}",
            headers=self._headers,
        )
        self._raise_for_status(response)
        return response.json()

    async def reply_text(self, reply_token: str, text: str) -> None:
        response = await self._client.post(
            f"{self._base_url}/v2/bot/message/reply",
            headers=self._headers,
            json={
                "replyToken": reply_token,
                "messages": [{"type": "text", "text": text}],
            },
        )
        self._raise_for_status(response)

    async def link_rich_menu(self, user_id: str, rich_menu_id: str) -> None:
        response = await self._client.post(
            f"{self._base_url}/v2/bot/user/{user_id}/richmenu/{rich_menu_id}",
            headers=self._headers,
        )
        self._raise_for_status(response)

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.is_success:
            return
        # Keep the body short; never include request headers (access token) here.
        raise LineAPIError(response.status_code, response.text[:500])

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
