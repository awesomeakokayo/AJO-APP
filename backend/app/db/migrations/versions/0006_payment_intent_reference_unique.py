"""Enforce unique non-null payment intent references.

Revision ID: 0006
Revises: 0005
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_payment_intents_reference", table_name="payment_intents")
    op.create_index(
        "uq_payment_intents_reference",
        "payment_intents",
        ["reference"],
        unique=True,
        postgresql_where=sa.text("reference IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_payment_intents_reference", table_name="payment_intents")
    op.create_index("ix_payment_intents_reference", "payment_intents", ["reference"])
