"""API tests: circles routes over live PostgreSQL via the ASGI app.

Builds a minimal FastAPI app around the circles router and overrides the auth
dependency, so every endpoint is exercised end-to-end (router + service +
repository). Unique phone numbers keep test data separate, mirroring the rest
of the suite.
"""

import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.auth.service import register
from app.circles.router import router as circles_router
from app.db import base as db_base

_ACTIVE: dict = {"user": None}


async def _new_user(session, phone, email, name):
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


def _payload(**overrides):
    payload = {
        "name": "HTTP Circle",
        "description": "via api",
        "circle_type": "private",
        "contribution_amount": 4000,
        "frequency": "monthly",
        "min_members": 3,
        "max_members": 4,
        "payout_order": "entry_order",
        "currency": "NGN",
    }
    payload.update(overrides)
    return payload


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(circles_router)

    async def _override_user() -> User:
        return _ACTIVE["user"]

    app.dependency_overrides[get_current_user] = _override_user
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _set_active(phone, email, name):
    async with db_base.async_session_factory() as s:
        user = await _new_user(s, phone, email, name)
        await s.commit()
    _ACTIVE["user"] = user
    return user


async def _add_member_via_http(client, org, circle_id, phone, email, name):
    """Invite (org) -> redeem (member) -> approve (org) -> accept rules (member)."""
    member = await _set_active(phone, email, name)
    _ACTIVE["user"] = org
    inv = (await client.post(f"/circles/{circle_id}/invitations", json={})).json()
    _ACTIVE["user"] = member
    resp = await client.post(f"/circles/invite/{inv['code']}/redeem")
    assert resp.status_code == 200, resp.text

    _ACTIVE["user"] = org
    jrs = (await client.get(f"/circles/{circle_id}/join-requests")).json()
    target = next(j for j in jrs if j["user_id"] == str(member.id))
    resp = await client.post(
        f"/circles/{circle_id}/join-requests/{target['id']}/decide",
        json={"decision": "approve"},
    )
    assert resp.status_code == 200, resp.text

    _ACTIVE["user"] = member
    resp = await client.post(f"/circles/{circle_id}/accept-rules", json={})
    assert resp.status_code == 200, resp.text
    return member


async def test_api_create_read_edit_404(client, clean_tables):
    org = await _set_active("+2348100000301", "api1@example.com", "Api Org")

    resp = await client.post("/circles", json=_payload(name="Api Created"))
    assert resp.status_code == 201, resp.text
    circle_id = resp.json()["id"]

    resp = await client.get(f"/circles/{circle_id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "draft"
    assert resp.json()["organizer_id"] == str(org.id)

    resp = await client.patch(f"/circles/{circle_id}", json={"name": "Api Renamed"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "Api Renamed"

    resp = await client.get(f"/circles/{uuid.uuid4()}")
    assert resp.status_code == 404

    resp = await client.get("/circles/me/memberships")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_api_lifecycle_terminal_and_reads(client, clean_tables):
    org = await _set_active("+2348100000311", "api11@example.com", "Api Org2")

    circle_id = (await client.post("/circles", json=_payload())).json()["id"]

    for idx in range(2):
        await _add_member_via_http(
            client,
            org,
            circle_id,
            f"+234810000031{3 + idx}",
            f"api1{idx + 2}@example.com",
            f"Api Mem{idx}",
        )

    _ACTIVE["user"] = org
    resp = await client.post(f"/circles/{circle_id}/mark-ready")
    assert resp.status_code == 200, resp.text
    resp = await client.post(f"/circles/{circle_id}/activate")
    assert resp.status_code == 200, resp.text

    resp = await client.get(f"/circles/{circle_id}/members")
    assert resp.status_code == 200
    assert len(resp.json()) == 3

    resp = await client.get(f"/circles/{circle_id}/schedules")
    assert resp.status_code == 200
    assert len(resp.json()) == 3

    resp = await client.get(f"/circles/{circle_id}/audit")
    assert resp.status_code == 200
    assert any(r["action"] == "circle.activated" for r in resp.json())

    resp = await client.get(f"/circles/{circle_id}/activity")
    assert resp.status_code == 200
    assert any(a["activity_type"] == "circle.activated" for a in resp.json())

    resp = await client.post(f"/circles/{circle_id}/complete")
    assert resp.status_code == 200
    resp = await client.post(f"/circles/{circle_id}/archive")
    assert resp.status_code == 200
    assert resp.json()["status"] == "archived"


async def test_api_join_requests_and_decide(client, clean_tables):
    org = await _set_active("+2348100000321", "api21@example.com", "Api Org3")

    circle_id = (await client.post("/circles", json=_payload(circle_type="public"))).json()["id"]
    await client.post(f"/circles/{circle_id}/start-forming")

    applicant = await _set_active("+2348100000322", "api22@example.com", "Appl")

    resp = await client.post(f"/circles/{circle_id}/join", json={"message": "hello"})
    assert resp.status_code == 201, resp.text
    join_id = resp.json()["id"]

    resp = await client.get(f"/circles/{circle_id}/join-requests")
    assert resp.status_code == 403  # non-organizer

    _ACTIVE["user"] = org
    resp = await client.get(f"/circles/{circle_id}/join-requests")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    resp = await client.post(
        f"/circles/{circle_id}/join-requests/{join_id}/decide",
        json={"decision": "approve"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "approved"

    resp = await client.post(
        f"/circles/{circle_id}/join-requests/{uuid.uuid4()}/decide",
        json={"decision": "approve"},
    )
    assert resp.status_code == 404

    _ACTIVE["user"] = applicant
    resp = await client.post(f"/circles/{circle_id}/accept-rules", json={"accept": True})
    assert resp.status_code == 200, resp.text


async def test_api_exit_remove_cancel_and_bad_decision(client, clean_tables):
    org = await _set_active("+2348100000331", "api31@example.com", "Api Org4")

    circle_id = (await client.post("/circles", json=_payload())).json()["id"]

    member = await _add_member_via_http(
        client, org, circle_id, "+2348100000332", "api32@example.com", "Api Mem2"
    )

    resp = await client.post(f"/circles/{circle_id}/exit", json={"reason": "bye"})
    assert resp.status_code == 200, resp.text

    _ACTIVE["user"] = org
    resp = await client.delete(f"/circles/{circle_id}/members/{member.id}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["detail"] == "Member removed"

    resp = await client.post(f"/circles/{circle_id}/members/{member.id}/exit/bogus")
    assert resp.status_code == 400

    resp = await client.post(f"/circles/{circle_id}/cancel")
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"


async def test_api_decide_exit_on_active_member(client, clean_tables):
    org = await _set_active("+2348100000341", "api41@example.com", "Api Org5")

    circle_id = (await client.post("/circles", json=_payload())).json()["id"]

    members = []
    for idx, phone_email in enumerate(
        [("+2348100000342", "api42@example.com"), ("+2348100000343", "api43@example.com")]
    ):
        _ACTIVE["user"] = org
        members.append(
            await _add_member_via_http(client, org, circle_id, *phone_email, f"Api Mem{idx}")
        )

    _ACTIVE["user"] = org
    await client.post(f"/circles/{circle_id}/mark-ready")
    await client.post(f"/circles/{circle_id}/activate")

    _ACTIVE["user"] = members[0]
    resp = await client.post(f"/circles/{circle_id}/exit", json={"reason": "moving"})
    assert resp.status_code == 200, resp.text

    _ACTIVE["user"] = org
    resp = await client.post(f"/circles/{circle_id}/members/{members[0].id}/exit/approve")
    assert resp.status_code == 200, resp.text

    _ACTIVE["user"] = members[1]
    await client.post(f"/circles/{circle_id}/exit", json={"reason": "busy"})

    _ACTIVE["user"] = org
    resp = await client.post(f"/circles/{circle_id}/members/{members[1].id}/exit/reject")
    assert resp.status_code == 200, resp.text
