"""Admin role seed + document verification type.

* Seeds the built-in ``admin`` role so the admin API can enforce RBAC via the
  UserRole/Role tables (idempotent by unique name).
* Adds ``document`` to the ``verification_type`` enum so a passport / driver's
  licence / voter-card verification is recorded as a document check instead of
  being mislabelled as a NIN verification.

Revision ID: 0011
Revises: 0010
"""

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _seed_admin_role() -> None:
    conn = op.get_bind()
    existing = conn.execute(sa.text("SELECT id FROM roles WHERE name = 'admin'")).scalar_one_or_none()
    if existing is None:
        conn.execute(
            sa.text(
                "INSERT INTO roles (id, name, description, created_at)"
                " VALUES (:id, 'admin', 'Platform administrator with elevated privileges', :now)"
            ),
            {"id": str(uuid.uuid4()), "now": datetime.now(timezone.utc)},
        )


def upgrade() -> None:
    _seed_admin_role()
    op.execute("ALTER TYPE verification_type ADD VALUE IF NOT EXISTS 'document'")


def downgrade() -> None:
    # PostgreSQL cannot drop enum values; leaving 'document' in the type is
    # harmless for the downgrade path.
    op.execute("DELETE FROM roles WHERE name = 'admin'")
