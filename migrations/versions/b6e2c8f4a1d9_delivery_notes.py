"""delivery notes: goods handed over to a company, invoiced later all together

New tables delivery_note and delivery_note_item. A delivery note has no number and no VAT; the invoice
that groups it is delivery_note.invoice_id (empty while pending).

Revision ID: b6e2c8f4a1d9
Revises: a9d3f5b7c2e1
Create Date: 2026-12-21 11:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.security import secure_public_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'b6e2c8f4a1d9'
down_revision: Union[str, Sequence[str], None] = 'a9d3f5b7c2e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _audit_columns() -> list[sa.Column]:
    """Return the audit and soft-delete columns every table has (see models.AuditMixin)."""
    return [
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('modified_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.String(length=100), nullable=True),
    ]


def upgrade() -> None:
    """Create the delivery notes and their lines."""
    op.create_table(
        'delivery_note',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('invoice_type', enum_column(e.InvoiceType), nullable=False),
        sa.Column('company_id', sa.Uuid(), nullable=False),
        sa.Column('invoice_id', sa.Uuid(), nullable=True),
        sa.Column('delivery_date', sa.Date(), nullable=False),
        sa.Column('customer_name', sa.String(length=200), nullable=True),
        sa.Column('customer_tax_id', sa.String(length=30), nullable=True),
        sa.Column('customer_address', sa.String(length=300), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['company_id'], ['company.id']),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoice.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_delivery_note_company_id'), 'delivery_note', ['company_id'])
    op.create_index(op.f('ix_delivery_note_invoice_id'), 'delivery_note', ['invoice_id'])
    op.create_table(
        'delivery_note_item',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('delivery_note_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=True),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('product_name', sa.String(length=200), nullable=True),
        sa.Column('species', sa.String(length=200), nullable=True),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('quantity', sa.Numeric(12, 3), nullable=False),
        sa.Column('unit', sa.String(length=20), nullable=False),
        sa.Column('unit_price', sa.Numeric(12, 4), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['delivery_note_id'], ['delivery_note.id']),
        sa.ForeignKeyConstraint(['product_id'], ['product.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_delivery_note_item_delivery_note_id'), 'delivery_note_item', ['delivery_note_id'])
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Drop the delivery notes (and every delivery note stored)."""
    op.drop_index(op.f('ix_delivery_note_item_delivery_note_id'), table_name='delivery_note_item')
    op.drop_table('delivery_note_item')
    op.drop_index(op.f('ix_delivery_note_invoice_id'), table_name='delivery_note')
    op.drop_index(op.f('ix_delivery_note_company_id'), table_name='delivery_note')
    op.drop_table('delivery_note')
    secure_public_schema(op.get_bind())
