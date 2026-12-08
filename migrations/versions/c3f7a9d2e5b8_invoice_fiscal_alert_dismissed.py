"""invoice: dismissed fiscal change alerts

Adds invoice.fiscal_alert_dismissed_key: the fingerprint of the company's fiscal data for which the
user chose "No rectificar esta factura" (the alert comes back if the data change again).

Revision ID: c3f7a9d2e5b8
Revises: b8e4f2a6c9d1
Create Date: 2026-12-08 19:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c3f7a9d2e5b8'
down_revision: Union[str, Sequence[str], None] = 'b8e4f2a6c9d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the column (no alert dismissed yet)."""
    op.add_column('invoice', sa.Column('fiscal_alert_dismissed_key', sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Drop the column."""
    op.drop_column('invoice', 'fiscal_alert_dismissed_key')
