"""API tests: wallet routes over live PostgreSQL via the ASGI app.

Builds a minimal FastAPI app around the wallet router and overrides the auth
dependency, exercising every endpoint end-to-end (router + service +
repository + ledger). Unique phone numbers keep test data separate.
"""

import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.auth.service import register
from app.db.base import async_session_factory
from app.wallet.router import router as wallet_router
from app.wallet.service import create_wallet, credit_wallet

_ACTIVE: dict = {"user": None}


async def _new_user(session, phone: str, email: str, name: str) -> User:
    user = await register(
        full_name=name,
        phone=phone,
        email=email,
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    await session.flush()
    return user


async def _set_active(phone: str, email: str, name: str) -> User:
    user = await _register_committed(phone, email, name)
    _ACTIVE["user"] = user
    return user


async def _register_committed(phone: str, email: str, name: str) -> User:
    async with async_session_factory() as s:
        user = await _new_user(s, phone, email, name)
        user.status = "active"
        await s.commit()
    return user


async def _unique_phone() -> str:
    return f"+23491{uuid.uuid4().hex[:9]}"


async def _unique_email(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(wallet_router)

    async def _override_user() -> User:
        if _ACTIVE["user"] is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=401, detail="Not authenticated")
        return _ACTIVE["user"]

    app.dependency_overrides[get_current_user] = _override_user
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def authenticated_user():
    user = await _set_active(await _unique_phone(), await _unique_email("router"), "Router User")
    return user


async def test_create_wallet_endpoint(client, authenticated_user):
    resp = await client.post("/wallets", json={"currency": "NGN"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["created"] is True
    assert body["wallet"]["currency"] == "NGN"
    assert body["wallet"]["status"] == "active"

    resp2 = await client.post("/wallets", json={"currency": "NGN"})
    assert resp2.status_code == 201
    assert resp2.json()["created"] is False
    assert resp2.json()["wallet"]["id"] == body["wallet"]["id"]


async def test_get_my_wallet_and_balance(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})

    body = (await client.get("/wallets/me")).json()
    wallet = body["wallet"]
    assert wallet["id"] is not None
    assert wallet["status"] == "active"
    assert wallet["balance"]["ledger"] == "0.00"
    assert wallet["balance"]["held"] == "0.00"
    assert wallet["balance"]["available"] == "0.00"

    balance = (await client.get("/wallets/me/balance")).json()
    assert balance["ledger_balance"] == "0.00"


async def test_balance_reflects_service_credit(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    async with async_session_factory() as session:
        await credit_wallet(session, user_id=authenticated_user.id, amount_kobo=125_000)
        await session.commit()

    balance = (await client.get("/wallets/me/balance")).json()
    assert balance["ledger_balance"] == "1250.00"

    txns = (await client.get("/wallets/me/transactions")).json()
    assert len(txns["transactions"]) == 1
    txn = txns["transactions"][0]
    assert txn["type"] == "wallet_credit"
    assert txn["status"] == "posted"

    detail = (await client.get(f"/wallets/me/transactions/{txn['id']}")).json()
    assert len(detail["entries"]) == 2
    assert any(e["entry_type"] == "credit" and e["amount"] == "1250.00" for e in detail["entries"])


async def test_transaction_filtering(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    async with async_session_factory() as session:
        await credit_wallet(session, user_id=authenticated_user.id, amount_kobo=10_000)
        await session.commit()

    filtered = (await client.get("/wallets/me/transactions?transaction_type=wallet_debit")).json()
    assert filtered["transactions"] == []
    filtered_credit = (
        await client.get("/wallets/me/transactions?transaction_type=wallet_credit")
    ).json()
    assert len(filtered_credit["transactions"]) == 1


async def test_holds_listing(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    async with async_session_factory() as session:
        await credit_wallet(session, user_id=authenticated_user.id, amount_kobo=100_000)
        from app.wallet.repository import get_default_wallet
        from app.wallet.service import create_hold

        wallet = await get_default_wallet(session, authenticated_user.id)
        await create_hold(session, wallet_id=wallet.id, amount_kobo=20_000, reason="escrow")
        await session.commit()

    holds = (await client.get("/wallets/me/holds")).json()
    assert len(holds["holds"]) == 1
    assert holds["holds"][0]["amount"] == "200.00"
    assert holds["holds"][0]["status"] == "active"


async def test_foreign_transaction_is_404(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    other = await _register_committed(
        await _unique_phone(), await _unique_email("other"), "Other User"
    )
    async with async_session_factory() as session:
        await create_wallet(session, other.id)
        txn, _ = await credit_wallet(session, user_id=other.id, amount_kobo=5_000)
        await session.commit()

    resp = await client.get(f"/wallets/me/transactions/{txn.id}")
    assert resp.status_code == 404


async def test_missing_wallet_returns_empty_lists(client, authenticated_user):
    me = (await client.get("/wallets/me")).json()["wallet"]
    assert me["id"] is None
    assert (await client.get("/wallets/me/transactions")).json()["transactions"] == []
    assert (await client.get("/wallets/me/holds")).json()["holds"] == []


async def test_unauthenticated_requests_rejected(client):
    _ACTIVE["user"] = None
    resp = await client.get("/wallets/me")
    assert resp.status_code == 401


async def test_list_wallets_endpoint(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    async with async_session_factory() as session:
        await create_wallet(session, authenticated_user.id, currency="USD")
        await session.commit()

    resp = await client.get("/wallets")
    assert resp.status_code == 200
    wallets = resp.json()["wallets"]
    assert {w["currency"] for w in wallets} == {"NGN", "USD"}
    assert all(w["balance"] is not None for w in wallets)


async def test_balance_without_wallet_is_404(client, authenticated_user):
    resp = await client.get("/wallets/me/balance")
    assert resp.status_code == 404


async def test_status_filter_and_detail_edges(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    async with async_session_factory() as session:
        await credit_wallet(session, user_id=authenticated_user.id, amount_kobo=10_000)
        await session.commit()

    posted = (await client.get("/wallets/me/transactions?status=posted")).json()
    assert len(posted["transactions"]) == 1
    assert (await client.get("/wallets/me/transactions?status=cancelled")).json() == {
        "transactions": []
    }

    ghost = uuid.uuid4()
    assert (await client.get(f"/wallets/me/transactions/{ghost}")).status_code == 404


async def test_detail_without_wallet_is_404(client, authenticated_user):
    ghost = uuid.uuid4()
    resp = await client.get(f"/wallets/me/transactions/{ghost}")
    assert resp.status_code == 404


async def test_holds_status_filter_and_limit(client, authenticated_user):
    await client.post("/wallets", json={"currency": "NGN"})
    async with async_session_factory() as session:
        await credit_wallet(session, user_id=authenticated_user.id, amount_kobo=100_000)
        from app.wallet.repository import get_default_wallet
        from app.wallet.service import create_hold, release_hold

        wallet = await get_default_wallet(session, authenticated_user.id)
        hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=20_000, reason="escrow")
        await release_hold(session, hold.id)
        await session.commit()

    active = (await client.get("/wallets/me/holds?status=active")).json()
    assert active["holds"] == []
    released = (await client.get("/wallets/me/holds?status=released&limit=5")).json()
    assert len(released["holds"]) == 1
    assert released["holds"][0]["status"] == "released"
