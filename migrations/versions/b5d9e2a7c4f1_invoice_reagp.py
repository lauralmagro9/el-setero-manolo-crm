"""invoice: buyer type, REAGP rates, per-company series and traceability data

Revision ID: b5d9e2a7c4f1
Revises: a8c4e1f7b2d3
Create Date: 2026-11-26 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.crm.views import INVOICE_BALANCE_BEFORE_REAGP
from el_setero_manolo_app.security import secure_public_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'b5d9e2a7c4f1'
down_revision: Union[str, Sequence[str], None] = 'a8c4e1f7b2d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Copy of the view as it is after this revision (later changes to views.py must not alter them)
NEW_INVOICE_BALANCE = """
CREATE VIEW invoice_balance AS
SELECT
    b.*,
    ROUND(b.total_amount - b.paid_amount, 2) AS outstanding_amount,
    CASE
        WHEN b.stored_status IN ('borrador', 'anulada') THEN b.stored_status
        WHEN b.paid_amount >= b.total_amount THEN 'pagada'
        WHEN b.due_date IS NOT NULL AND b.due_date < CURRENT_DATE THEN 'vencida'
        ELSE 'emitida'
    END AS status
FROM (
    -- Total = base + VAT + REAGP compensation - IRPF withholding (on base + compensation)
    SELECT
        c.invoice_id, c.order_id, c.customer_name, c.invoice_number, c.issue_date, c.due_date,
        c.stored_status, c.total_before_tax,
        ROUND(c.total_with_vat + c.compensation_amount
              - ROUND((c.total_before_tax + c.compensation_amount) * c.withholding_rate, 2), 2) AS total_amount,
        c.paid_amount
    FROM (
        SELECT a.*, ROUND(a.total_before_tax * a.compensation_rate, 2) AS compensation_amount
        FROM (
            SELECT
                i.id AS invoice_id,
                i.order_id,
                COALESCE(i.customer_name, (SELECT c.name FROM orders o JOIN company c ON c.id = o.company_id
                  WHERE o.id = i.order_id)) AS customer_name,
                i.invoice_number,
                i.issue_date,
                i.due_date,
                i.status AS stored_status,
                COALESCE(i.compensation_rate, 0) AS compensation_rate,
                COALESCE(i.withholding_rate, 0) AS withholding_rate,
                (SELECT ROUND(COALESCE(SUM(t.quantity * t.unit_price), 0), 2) FROM invoice_item t
                  WHERE t.invoice_id = i.id AND t.deleted_at IS NULL) AS total_before_tax,
                (SELECT ROUND(COALESCE(SUM(t.quantity * t.unit_price * (1 + t.tax_rate)), 0), 2) FROM invoice_item t
                  WHERE t.invoice_id = i.id AND t.deleted_at IS NULL) AS total_with_vat,
                (SELECT ROUND(COALESCE(SUM(y.amount), 0), 2) FROM payment y
                  WHERE y.invoice_id = i.id AND y.deleted_at IS NULL) AS paid_amount
            FROM invoice i
            WHERE i.deleted_at IS NULL
        ) a
    ) c
) b
"""

def upgrade() -> None:
    """Store who buys and the REAGP rates of each invoice (every existing one: individual, no REAGP)."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    op.add_column('invoice', sa.Column('buyer_type', enum_column(e.BuyerType), nullable=False,
                                       server_default=e.BuyerType.INDIVIDUAL.value))
    op.add_column('invoice', sa.Column('compensation_rate', sa.Numeric(5, 4), nullable=False, server_default='0'))
    op.add_column('invoice', sa.Column('withholding_rate', sa.Numeric(5, 4), nullable=False, server_default='0'))
    op.add_column('invoice', sa.Column('traceability_number', sa.String(length=50), nullable=True))
    op.create_unique_constraint('invoice_traceability_number_key', 'invoice', ['traceability_number'])
    op.add_column('invoice_item', sa.Column('species', sa.String(length=200), nullable=True))
    op.add_column('company', sa.Column('receipt_series', sa.Integer(), nullable=True))
    op.create_unique_constraint('company_receipt_series_key', 'company', ['receipt_series'])
    op.add_column('invoice', sa.Column('series_key', sa.String(length=20), nullable=False, server_default=''))
    op.drop_constraint('uq_invoice_series_number', 'invoice', type_='unique')
    op.create_unique_constraint('uq_invoice_series_number', 'invoice',
                                ['invoice_type', 'series_key', 'fiscal_year', 'sequence_number'])
    op.add_column('invoice_counter', sa.Column('series_key', sa.String(length=20), nullable=False, server_default=''))
    op.drop_constraint('invoice_counter_pkey', 'invoice_counter', type_='primary')
    op.create_primary_key('invoice_counter_pkey', 'invoice_counter', ['invoice_type', 'series_key', 'fiscal_year'])
    op.execute(NEW_INVOICE_BALANCE)
    secure_public_schema(op.get_bind())  # a recreated view gets Supabase's default grants back


def downgrade() -> None:
    """Drop the REAGP columns and restore the previous view."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    # Fails if company series were already used: their numbers would collide in the general one
    op.drop_constraint('invoice_counter_pkey', 'invoice_counter', type_='primary')
    op.drop_column('invoice_counter', 'series_key')
    op.create_primary_key('invoice_counter_pkey', 'invoice_counter', ['invoice_type', 'fiscal_year'])
    op.drop_constraint('uq_invoice_series_number', 'invoice', type_='unique')
    op.drop_column('invoice', 'series_key')
    op.create_unique_constraint('uq_invoice_series_number', 'invoice',
                                ['invoice_type', 'fiscal_year', 'sequence_number'])
    op.drop_constraint('company_receipt_series_key', 'company', type_='unique')
    op.drop_column('company', 'receipt_series')
    op.drop_column('invoice_item', 'species')
    op.drop_constraint('invoice_traceability_number_key', 'invoice', type_='unique')
    op.drop_column('invoice', 'traceability_number')
    op.drop_column('invoice', 'withholding_rate')
    op.drop_column('invoice', 'compensation_rate')
    op.drop_column('invoice', 'buyer_type')
    op.execute(INVOICE_BALANCE_BEFORE_REAGP)
    secure_public_schema(op.get_bind())
