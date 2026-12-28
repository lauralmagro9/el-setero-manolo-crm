"""products: the same name with another species or description

The name of a product no longer has to be unique by itself: only its name, species and description together.

Revision ID: e7b4f2a9d1c8
Revises: d5a8c3e1f6b4
Create Date: 2026-12-28 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e7b4f2a9d1c8'
down_revision: Union[str, Sequence[str], None] = 'd5a8c3e1f6b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_INDEX, NEW_INDEX = 'uq_product_name', 'uq_product_name_species_description'
LIVE_ROWS = sa.text('deleted_at IS NULL')


def upgrade() -> None:
    """Make name, species and description unique together instead of the name alone."""
    op.create_index(
        NEW_INDEX, 'product',
        ['name', sa.text("coalesce(species, '')"), sa.text("md5(coalesce(description, ''))")],
        unique=True, postgresql_where=LIVE_ROWS,
    )
    op.drop_index(OLD_INDEX, table_name='product')


def downgrade() -> None:
    """Go back to unique names (fails while two live products share one: rename them first)."""
    op.create_index(OLD_INDEX, 'product', ['name'], unique=True, postgresql_where=LIVE_ROWS)
    op.drop_index(NEW_INDEX, table_name='product')
