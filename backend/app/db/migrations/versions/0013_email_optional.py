"""email_optional

Phone-first registration: email is no longer required to create an account.
The column is now nullable; users add (and verify) an email later from
Settings. The unique index remains and Postgres allows multiple NULLs.

Revision ID: 0013
Revises: 0012
Create Date: 2026-08-15 12:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "email", existing_type=sa.String(255), nullable=True)


def downgrade() -> None:
    # Restoring NOT NULL requires every row to have a value; backfill any
    # phone-first accounts with a per-user placeholder so the constraint holds.
    op.execute(
        "UPDATE users SET email = 'unknown-' || id::text || '@ajo.invalid' "
        "WHERE email IS NULL"
    )
    op.alter_column("users", "email", existing_type=sa.String(255), nullable=False)
