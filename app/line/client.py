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
        data_base_url: str = "https://api-data.line.me",
    ) -> None:
        self._access_token = access_token
        self._base_url = base_url.rstrip("/")
        self._data_base_url = data_base_url.rstrip("/")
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
        await self.reply_messages(reply_token, [{"type": "text", "text": text}])

    async def reply_messages(self, reply_token: str, messages: list[dict]) -> None:
        response = await self._client.post(
            f"{self._base_url}/v2/bot/message/reply",
            headers=self._headers,
            json={
                "replyToken": reply_token,
                "messages": messages,
            },
        )
        self._raise_for_status(response)

    async def link_rich_menu(self, user_id: str, rich_menu_id: str) -> None:
        response = await self._client.post(
            f"{self._base_url}/v2/bot/user/{user_id}/richmenu/{rich_menu_id}",
            headers=self._headers,
        )
        self._raise_for_status(response)

    async def create_rich_menu(self, payload: dict[str, Any]) -> str:
        response = await self._client.post(
            f"{self._base_url}/v2/bot/richmenu",
            headers={**self._headers, "Content-Type": "application/json"},
            json=payload,
        )
        self._raise_for_status(response)
        rich_menu_id = response.json().get("richMenuId")
        if not rich_menu_id:
            raise LineAPIError(response.status_code, "response has no richMenuId")
        return str(rich_menu_id)

    async def upload_rich_menu_image(
        self,
        rich_menu_id: str,
        content: bytes,
        content_type: str = "image/png",
    ) -> None:
        response = await self._client.post(
            f"{self._data_base_url}/v2/bot/richmenu/{rich_menu_id}/content",
            headers={**self._headers, "Content-Type": content_type},
            content=content,
        )
        self._raise_for_status(response)

    async def list_rich_menus(self) -> list[dict[str, Any]]:
        response = await self._client.get(
            f"{self._base_url}/v2/bot/richmenu/list",
            headers=self._headers,
        )
        self._raise_for_status(response)
        rich_menus = response.json().get("richmenus") or []
        return [menu for menu in rich_menus if isinstance(menu, dict)]

    async def delete_rich_menu(self, rich_menu_id: str) -> None:
        response = await self._client.delete(
            f"{self._base_url}/v2/bot/richmenu/{rich_menu_id}",
            headers=self._headers,
        )
        self._raise_for_status(response)

    async def set_default_rich_menu(self, rich_menu_id: str) -> None:
        response = await self._client.post(
            f"{self._base_url}/v2/bot/user/all/richmenu/{rich_menu_id}",
            headers=self._headers,
        )
        self._raise_for_status(response)

    async def get_default_rich_menu(self) -> str | None:
        response = await self._client.get(
            f"{self._base_url}/v2/bot/user/all/richmenu",
            headers=self._headers,
        )
        if response.status_code == 404:
            return None
        self._raise_for_status(response)
        rich_menu_id = response.json().get("richMenuId")
        return str(rich_menu_id) if rich_menu_id else None

    async def unlink_default_rich_menu(self) -> None:
        response = await self._client.delete(
            f"{self._base_url}/v2/bot/user/all/richmenu",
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
