"""invoice: voiding, rectifying documents and REAGP receipts that cover traceability documents

The traceability number becomes unique only among documents that are not voided.

Revision ID: c7e3a1f9b2d4
Revises: a4d8f2b6c1e9
Create Date: 2026-12-04 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app.security import secure_public_schema


# revision identifiers, used by Alembic.
revision: str = 'c7e3a1f9b2d4'
down_revision: Union[str, Sequence[str], None] = 'a4d8f2b6c1e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = 'ck_invoicestatus'
OLD_STATUSES = ('borrador', 'emitida', 'anulada')
NEW_STATUSES = OLD_STATUSES + ('convertido', 'rectificada')

# Copies of the view before and after this revision (later changes to views.py must not alter them)
PREVIOUS_INVOICE_BALANCE = """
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

NEW_INVOICE_BALANCE = """
CREATE VIEW invoice_balance AS
SELECT
    b.*,
    ROUND(b.total_amount - b.paid_amount, 2) AS outstanding_amount,
    CASE
        -- Documents that no longer count as a sale keep their stored state (see enums.NOT_COUNTED_STATUSES)
        WHEN b.stored_status IN ('borrador', 'anulada', 'convertido', 'rectificada') THEN b.stored_status
        WHEN b.paid_amount >= b.total_amount THEN 'pagada'
        WHEN b.due_date IS NOT NULL AND b.due_date < CURRENT_DATE THEN 'vencida'
        ELSE 'emitida'
    END AS status
FROM (
    -- Total = base + VAT + REAGP compensation - IRPF withholding (on base + compensation)
    SELECT
        c.invoice_id, c.order_id, c.company_id, c.buyer_type, c.customer_name, c.invoice_number,
        c.issue_date, c.operation_date, c.due_date, c.stored_status, c.total_before_tax,
        c.compensation_amount, c.withholding_amount,
        ROUND(c.total_with_vat + c.compensation_amount - c.withholding_amount, 2) AS total_amount,
        c.paid_amount
    FROM (
        SELECT d.*, ROUND((d.total_before_tax + d.compensation_amount) * d.withholding_rate, 2) AS withholding_amount
        FROM (
            SELECT a.*, ROUND(a.total_before_tax * a.compensation_rate, 2) AS compensation_amount
            FROM (
                SELECT
                    i.id AS invoice_id,
                    i.order_id,
                    i.company_id,
                    i.buyer_type,
                    COALESCE(i.customer_name, (SELECT c.name FROM orders o JOIN company c ON c.id = o.company_id
                      WHERE o.id = i.order_id)) AS customer_name,
                    i.invoice_number,
                    i.issue_date,
                    COALESCE(i.operation_date, i.issue_date) AS operation_date,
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
        ) d
    ) c
) b
"""


def _status_check(values: tuple[str, ...]) -> str:
    """Return the CHECK expression restricting invoice.status to `values`."""
    quoted = ", ".join("'" + v + "'" for v in values)
    return f"status IN ({quoted})"


def upgrade() -> None:
    """Add the void and rectification data, the new states and the invoice_source table."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    op.add_column('invoice', sa.Column('void_reason', sa.Text(), nullable=True))
    op.add_column('invoice', sa.Column('voided_at', sa.DateTime(), nullable=True))
    op.add_column('invoice', sa.Column('rectified_invoice_id', sa.Uuid(), nullable=True))
    op.add_column('invoice', sa.Column('rectification_reason', sa.Text(), nullable=True))
    op.create_foreign_key('invoice_rectified_invoice_id_fkey', 'invoice', 'invoice', ['rectified_invoice_id'], ['id'])
    op.create_index(op.f('ix_invoice_rectified_invoice_id'), 'invoice', ['rectified_invoice_id'], unique=False)
    op.drop_constraint(CONSTRAINT, 'invoice', type_='check')
    op.create_check_constraint(CONSTRAINT, 'invoice', _status_check(NEW_STATUSES))
    # A voided receipt frees its traceability number, so the document can be converted again
    op.drop_constraint('invoice_traceability_number_key', 'invoice', type_='unique')
    op.create_index('uq_invoice_traceability_number', 'invoice', ['traceability_number'], unique=True,
                    postgresql_where=sa.text("status <> 'anulada' AND deleted_at IS NULL"))
    op.create_table(
        'invoice_source',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('receipt_id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('modified_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(['receipt_id'], ['invoice.id']),
        sa.ForeignKeyConstraint(['source_id'], ['invoice.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('receipt_id', 'source_id'),
    )
    op.create_index(op.f('ix_invoice_source_receipt_id'), 'invoice_source', ['receipt_id'], unique=False)
    op.create_index(op.f('ix_invoice_source_source_id'), 'invoice_source', ['source_id'], unique=False)
    op.execute(NEW_INVOICE_BALANCE)
    secure_public_schema(op.get_bind())  # new table and recreated view: RLS and Supabase grants


def downgrade() -> None:
    """Drop the new data; fails while documents use the new states (they would be lost)."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    op.drop_table('invoice_source')
    op.drop_index('uq_invoice_traceability_number', table_name='invoice')
    op.create_unique_constraint('invoice_traceability_number_key', 'invoice', ['traceability_number'])
    op.drop_constraint(CONSTRAINT, 'invoice', type_='check')
    op.create_check_constraint(CONSTRAINT, 'invoice', _status_check(OLD_STATUSES))
    op.drop_index(op.f('ix_invoice_rectified_invoice_id'), table_name='invoice')
    op.drop_constraint('invoice_rectified_invoice_id_fkey', 'invoice', type_='foreignkey')
    op.drop_column('invoice', 'rectification_reason')
    op.drop_column('invoice', 'rectified_invoice_id')
    op.drop_column('invoice', 'voided_at')
    op.drop_column('invoice', 'void_reason')
    op.execute(PREVIOUS_INVOICE_BALANCE)
    secure_public_schema(op.get_bind())
