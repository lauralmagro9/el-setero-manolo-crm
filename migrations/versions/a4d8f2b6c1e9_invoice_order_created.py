"""remember whether an invoice created its order

Revision ID: a4d8f2b6c1e9
Revises: e2b7c4a9f1d3
Create Date: 2026-11-30 11:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a4d8f2b6c1e9'
down_revision: Union[str, Sequence[str], None] = 'e2b7c4a9f1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add invoice.order_created; every existing invoice created its own order."""
    op.add_column('invoice', sa.Column('order_created', sa.Boolean(), server_default=sa.text('true'), nullable=False))


def downgrade() -> None:
    """Drop the column."""
    op.drop_column('invoice', 'order_created')
