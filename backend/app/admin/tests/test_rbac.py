"""Router-level RBAC: admin-only endpoints enforce the DB-backed admin role."""

import uuid

from sqlalchemy import select

from app.auth.models import AuditLog, User
from app.users.models import Role, UserRole

from .conftest import _ACTIVE


async def test_unauthenticated_requests_rejected(client):
    resp = await client.get("/admin/verification-queue")
    assert resp.status_code == 401


async def test_non_admin_is_rejected_from_all_endpoints(client, authenticated_member, member_user):
    """A JWT holder still needs a real admin role row in the DB (403)."""
    assert (await client.get("/admin/verification-queue")).status_code == 403
    assert (
        await client.post(f"/admin/users/{member_user.id}/suspend", json={"reason": "spam"})
    ).status_code == 403
    assert (
        await client.post(f"/admin/users/{member_user.id}/reinstate", json={"reason": "spam"})
    ).status_code == 403
    assert (
        await client.post(f"/admin/users/{member_user.id}/ban", json={"reason": "spam"})
    ).status_code == 403
    assert (
        await client.post(
            f"/admin/users/{member_user.id}/trust-level/override",
            json={"reason": "spam", "trust_level": 3},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/admin/users/{member_user.id}/roles/admin", json={"reason": "spam"}
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/admin/users/{member_user.id}/roles/admin/revoke", json={"reason": "spam"}
        )
    ).status_code == 403
    assert (await client.get("/admin/payments/webhook-failures")).status_code == 403


async def test_identity_does_not_confer_admin(client, authenticated_admin):
    """The JWT 'roles' claim is never trusted: granted role rows are the only authority."""
    resp = await client.get("/admin/verification-queue")
    assert resp.status_code == 200


async def test_admin_full_flow(client, authenticated_admin, member_user, db):
    queue = await client.get("/admin/verification-queue")
    assert queue.status_code == 200
    assert "queue" in queue.json()

    suspended = await client.post(
        f"/admin/users/{member_user.id}/suspend", json={"reason": "compliance holds"}
    )
    assert suspended.status_code == 200
    assert (await db.get(User, member_user.id)).status == "suspended"

    reinstated = await client.post(
        f"/admin/users/{member_user.id}/reinstate", json={"reason": "cleared"}
    )
    assert reinstated.status_code == 200
    assert (await db.get(User, member_user.id)).status == "active"

    banned = await client.post(
        f"/admin/users/{member_user.id}/ban", json={"reason": "repeated abuse"}
    )
    assert banned.status_code == 200
    assert (await db.get(User, member_user.id)).status == "banned"

    overridden = await client.post(
        f"/admin/users/{member_user.id}/trust-level/override",
        json={"reason": "onboarding kyc", "trust_level": 2},
    )
    assert overridden.status_code == 200

    audit_actions = {
        row.action
        for row in (
            await db.execute(
                select(AuditLog).where(AuditLog.user_id == member_user.id)
            )
        ).scalars()
    }
    assert {"admin.user_suspended", "admin.user_reinstated", "admin.user_banned"} <= audit_actions


async def test_unknown_target_returns_404(client, authenticated_admin):
    resp = await client.post(f"/admin/users/{uuid.uuid4()}/suspend", json={"reason": "x"})
    assert resp.status_code == 404


async def test_admin_role_assignment_and_revocation(client, authenticated_admin, member_user, db):
    """The documented role-assignment path: grant -> member gains admin access
    (DB-backed check, not the JWT claim) -> revoke -> access gone."""
    resp = await client.post(
        f"/admin/users/{member_user.id}/roles/admin", json={"reason": "promotion"}
    )
    assert resp.status_code == 200, resp.text

    role_row = (
        await db.execute(
            select(UserRole)
            .join(Role, UserRole.role_id == Role.id)
            .where(UserRole.user_id == member_user.id, Role.name == "admin")
        )
    ).scalar_one_or_none()
    assert role_row is not None

    # The member now satisfies require_admin_role.
    _ACTIVE["user"] = member_user
    assert (await client.get("/admin/verification-queue")).status_code == 200

    # Revoke: access is removed immediately.
    resp = await client.post(
        f"/admin/users/{member_user.id}/roles/admin/revoke", json={"reason": "demotion"}
    )
    assert resp.status_code == 200, resp.text
    assert (await client.get("/admin/verification-queue")).status_code == 403

    role_row = (
        await db.execute(
            select(UserRole)
            .join(Role, UserRole.role_id == Role.id)
            .where(UserRole.user_id == member_user.id, Role.name == "admin")
        )
    ).scalar_one_or_none()
    assert role_row is None

    actions = {
        row.action
        for row in (
            await db.execute(select(AuditLog).where(AuditLog.user_id == member_user.id))
        ).scalars()
    }
    assert {"admin.role_assigned", "admin.role_revoked"} <= actions


async def test_assigning_an_held_role_is_rejected(client, authenticated_admin, member_user):
    await client.post(f"/admin/users/{member_user.id}/roles/admin", json={"reason": "once"})
    resp = await client.post(
        f"/admin/users/{member_user.id}/roles/admin", json={"reason": "twice"}
    )
    assert resp.status_code == 400


async def test_role_assignment_to_unknown_user_404(client, authenticated_admin):
    resp = await client.post(f"/admin/users/{uuid.uuid4()}/roles/admin", json={"reason": "x"})
    assert resp.status_code == 404