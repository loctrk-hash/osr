from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.deps import get_current_line_user
from app.services.invite_service import InviteError


def _as_owner(app) -> None:
    app.dependency_overrides[get_current_line_user] = lambda: "Uowner"
    app.state.mysql_pool = object()


async def test_owner_api_requires_bearer_token(client) -> None:
    response = await client.get("/api/owner/invites/pending")
    assert response.status_code == 401


async def test_owner_api_returns_503_without_mysql(app, client) -> None:
    app.dependency_overrides[get_current_line_user] = lambda: "Uowner"
    app.state.mysql_pool = None

    response = await client.get("/api/owner/invites/pending")

    assert response.status_code == 503


async def test_list_pending_invites(app, client) -> None:
    _as_owner(app)
    sample = {
        "id": 7,
        "shopId": "shop1",
        "shopName": "One",
        "inviteCode": "ABCD2345",
        "guestLineId": "Uguest",
        "guestNickName": "小明",
        "guestDescription": "hi",
        "requestedRoleId": "FOH",
    }
    with patch(
        "app.routers.owner_invites.invite_service.list_pending_for_owner",
        new_callable=AsyncMock,
        return_value=[sample],
    ) as mock_list:
        response = await client.get("/api/owner/invites/pending")

    assert response.status_code == 200
    assert response.json() == {"invites": [sample]}
    mock_list.assert_awaited_once()


async def test_list_codes(app, client) -> None:
    _as_owner(app)
    with patch(
        "app.routers.owner_invites.invite_service.list_codes_for_owner",
        new_callable=AsyncMock,
        return_value=[{"id": 1, "inviteCode": "ABCD2345"}],
    ):
        response = await client.get("/api/owner/invites/codes")

    assert response.status_code == 200
    assert response.json() == {"codes": [{"id": 1, "inviteCode": "ABCD2345"}]}


async def test_create_invite(app, client) -> None:
    _as_owner(app)
    created = {"id": 1, "shopId": "shop1", "inviteCode": "ABCD2345", "state": "awaiting_guest"}
    with patch(
        "app.routers.owner_invites.invite_service.create_invite",
        new_callable=AsyncMock,
        return_value=created,
    ) as mock_create:
        response = await client.post(
            "/api/owner/invites", json={"shopId": "shop1", "roleId": "FOH"}
        )

    assert response.status_code == 201
    assert response.json() == created
    args = mock_create.await_args.args
    assert args[1:] == ("Uowner", "shop1", "FOH")


async def test_create_invite_maps_forbidden_to_403(app, client) -> None:
    _as_owner(app)
    with patch(
        "app.routers.owner_invites.invite_service.create_invite",
        new_callable=AsyncMock,
        side_effect=InviteError("forbidden"),
    ):
        response = await client.post(
            "/api/owner/invites", json={"shopId": "shop1", "roleId": "FOH"}
        )

    assert response.status_code == 403
    assert response.json()["detail"] == "forbidden"


async def test_approve_invite(app, client) -> None:
    _as_owner(app)
    with patch(
        "app.routers.owner_invites.invite_service.approve_invite",
        new_callable=AsyncMock,
        return_value={"inviteId": 7, "state": "approved", "roleId": "cashier"},
    ) as mock_approve:
        response = await client.post(
            "/api/owner/invites/7/approve", json={"roleId": "cashier"}
        )

    assert response.status_code == 200
    assert response.json()["state"] == "approved"
    assert mock_approve.await_args.args[1:] == ("Uowner", 7, "cashier")


async def test_reject_invite(app, client) -> None:
    _as_owner(app)
    with patch(
        "app.routers.owner_invites.invite_service.reject_invite",
        new_callable=AsyncMock,
        return_value={"inviteId": 7, "state": "rejected"},
    ) as mock_reject:
        response = await client.post(
            "/api/owner/invites/7/reject", json={"reason": "資料不完整"}
        )

    assert response.status_code == 200
    assert mock_reject.await_args.args[1:] == ("Uowner", 7, "資料不完整")


async def test_reject_invite_invalid_state_maps_to_409(app, client) -> None:
    _as_owner(app)
    with patch(
        "app.routers.owner_invites.invite_service.reject_invite",
        new_callable=AsyncMock,
        side_effect=InviteError("invalid_state"),
    ):
        response = await client.post("/api/owner/invites/7/reject", json={})

    assert response.status_code == 409
