"""delivery notes: the order they deliver

A delivery note can be made from an order: delivery_note.order_id and, line by line,
delivery_note_item.order_item_id. The invoice that groups the note then uses that order.

Revision ID: d5a8c3e1f6b4
Revises: b7f2d4a9c6e3
Create Date: 2026-12-23 16:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd5a8c3e1f6b4'
down_revision: Union[str, Sequence[str], None] = 'b7f2d4a9c6e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ORDER_KEY, ITEM_KEY = 'delivery_note_order_id_fkey', 'delivery_note_item_order_item_id_fkey'


def upgrade() -> None:
    """Add the references to the order and to its lines."""
    op.add_column('delivery_note', sa.Column('order_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(ORDER_KEY, 'delivery_note', 'orders', ['order_id'], ['id'])
    op.create_index(op.f('ix_delivery_note_order_id'), 'delivery_note', ['order_id'])
    op.add_column('delivery_note_item', sa.Column('order_item_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(ITEM_KEY, 'delivery_note_item', 'order_item', ['order_item_id'], ['id'])


def downgrade() -> None:
    """Drop the references."""
    op.drop_constraint(ITEM_KEY, 'delivery_note_item', type_='foreignkey')
    op.drop_column('delivery_note_item', 'order_item_id')
    op.drop_index(op.f('ix_delivery_note_order_id'), table_name='delivery_note')
    op.drop_constraint(ORDER_KEY, 'delivery_note', type_='foreignkey')
    op.drop_column('delivery_note', 'order_id')
