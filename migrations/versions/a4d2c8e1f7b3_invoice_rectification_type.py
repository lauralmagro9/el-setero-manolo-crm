"""invoice: rectifications by substitution or by differences

Adds invoice.rectification_type: every existing rectifying document replaced its original
("sustitucion"). A rectification by differences holds only the adjustment and is collected on its
original, so invoice_balance gains due_amount (what is collected on each document).

Revision ID: a4d2c8e1f7b3
Revises: f3b8d1e6a9c2
Create Date: 2026-12-08 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.security import secure_public_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'a4d2c8e1f7b3'
down_revision: Union[str, Sequence[str], None] = 'f3b8d1e6a9c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Frozen copy of the view of the previous revision (f3b8d1e6a9c2)
PREVIOUS_INVOICE_BALANCE = """
CREATE VIEW invoice_balance AS
SELECT
    b.*,
    ROUND(b.total_amount - b.paid_amount, 2) AS outstanding_amount,
    CASE
        WHEN b.stored_status IN ('borrador', 'anulada', 'convertido', 'rectificada', 'sustituido') THEN b.stored_status
        WHEN b.paid_amount >= b.total_amount THEN 'pagada'
        WHEN b.due_date IS NOT NULL AND b.due_date < CURRENT_DATE THEN 'vencida'
        ELSE 'emitida'
    END AS status
FROM (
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
# Frozen copy of the view this revision creates
NEW_INVOICE_BALANCE = """
CREATE VIEW invoice_balance AS
WITH b AS (
    -- Total = base + VAT + REAGP compensation - IRPF withholding (on base + compensation)
    SELECT
        c.invoice_id, c.order_id, c.company_id, c.buyer_type, c.customer_name, c.invoice_number,
        c.issue_date, c.operation_date, c.due_date, c.stored_status, c.total_before_tax,
        c.compensation_amount, c.withholding_amount,
        ROUND(c.total_with_vat + c.compensation_amount - c.withholding_amount, 2) AS total_amount,
        c.rectified_invoice_id, c.rectification_type, c.paid_amount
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
                    i.rectified_invoice_id,
                    i.rectification_type,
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
), due AS (
    -- A rectification by differences is collected on its original: it adds (or takes off) its total there
    SELECT
        b.*,
        CASE WHEN b.rectification_type = 'diferencias' THEN 0
             ELSE b.total_amount + COALESCE((SELECT SUM(x.total_amount) FROM b x
               WHERE x.rectified_invoice_id = b.invoice_id AND x.rectification_type = 'diferencias'
                 AND x.stored_status = 'emitida'), 0)
        END AS due_amount
    FROM b
)
SELECT
    due.*,
    CASE WHEN due.rectification_type = 'diferencias' THEN 0
         ELSE ROUND(due.due_amount - due.paid_amount, 2) END AS outstanding_amount,
    CASE
        -- Documents that no longer count as a sale keep their stored state (see enums.NOT_COUNTED_STATUSES)
        WHEN due.stored_status IN ('borrador', 'anulada', 'convertido', 'rectificada', 'sustituido') THEN due.stored_status
        -- Nothing is collected on a rectification by differences (see due_amount)
        WHEN due.rectification_type = 'diferencias' THEN due.stored_status
        WHEN due.paid_amount >= due.due_amount THEN 'pagada'
        WHEN due.due_date IS NOT NULL AND due.due_date < CURRENT_DATE THEN 'vencida'
        ELSE 'emitida'
    END AS status
FROM due
"""


def upgrade() -> None:
    """Add the rectification type (existing rectifying documents: by substitution) and due_amount."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    op.add_column('invoice', sa.Column('rectification_type', enum_column(e.RectificationType), nullable=True))
    op.execute(
        f"UPDATE invoice SET rectification_type = '{e.RectificationType.SUBSTITUTION.value}' "
        "WHERE rectified_invoice_id IS NOT NULL"
    )
    op.execute(NEW_INVOICE_BALANCE)
    secure_public_schema(op.get_bind())  # recreated view: RLS and Supabase grants


def downgrade() -> None:
    """Drop the rectification type; fails while rectifications by differences exist."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    has_differences = op.get_bind().execute(sa.text(
        f"SELECT 1 FROM invoice WHERE rectification_type = '{e.RectificationType.DIFFERENCES.value}' LIMIT 1"
    )).first()
    if has_differences:
        raise RuntimeError("There are rectifications by differences: void them before downgrading")
    op.drop_column('invoice', 'rectification_type')
    op.execute(PREVIOUS_INVOICE_BALANCE)
    secure_public_schema(op.get_bind())
