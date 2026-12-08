"""invoice: tickets replaced by a VDA receipt with the buyer's data, and traceability numbers kept on rectification

Adds the "sustituido" state and invoice.replaces_invoice_id. The traceability number becomes unique only
among documents that count, so a rectifying receipt can keep the one of the receipt it replaces.

Revision ID: f3b8d1e6a9c2
Revises: e9a5c3d7f2b8
Create Date: 2026-12-08 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app.security import secure_public_schema


# revision identifiers, used by Alembic.
revision: str = 'f3b8d1e6a9c2'
down_revision: Union[str, Sequence[str], None] = 'e9a5c3d7f2b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = 'ck_invoicestatus'
OLD_STATUSES = ('borrador', 'emitida', 'anulada', 'convertido', 'rectificada')
NEW_STATUSES = OLD_STATUSES + ('sustituido',)
OLD_TRACEABILITY_WHERE = "status <> 'anulada' AND deleted_at IS NULL"
NEW_TRACEABILITY_WHERE = "status NOT IN ('anulada', 'rectificada', 'convertido', 'sustituido') AND deleted_at IS NULL"
# Company letters starting with this prefix are kept for the rectifying series of each customer (RA-0001):
# with [invoicing.reagp] company_letters = A..Z they are the 18th (R), 44th (RR), 70th (RRR)... letters
RESERVED_LETTER_POSITION, ALPHABET_LENGTH = 18, 26

# Body of the view shared by both versions; only the states that keep their stored value change
INVOICE_BALANCE = """
CREATE VIEW invoice_balance AS
SELECT
    b.*,
    ROUND(b.total_amount - b.paid_amount, 2) AS outstanding_amount,
    CASE
        -- Documents that no longer count as a sale keep their stored state (see enums.NOT_COUNTED_STATUSES)
        WHEN b.stored_status IN ({kept}) THEN b.stored_status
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


def _quoted(values: tuple[str, ...]) -> str:
    """Return the values as a SQL list of string literals."""
    return ", ".join("'" + v + "'" for v in values)


def _view(kept: tuple[str, ...]) -> str:
    """Return the CREATE VIEW of invoice_balance keeping the stored state of `kept`."""
    return INVOICE_BALANCE.format(kept=_quoted(kept))


def _check_reserved_letters() -> None:
    """Stop when a company already holds a letter now kept for the rectifying series (R, RR...)."""
    taken = op.get_bind().execute(sa.text(
        "SELECT name FROM company WHERE receipt_series IS NOT NULL "
        "AND (receipt_series - :position) % :length = 0 AND receipt_series >= :position"
    ), {"position": RESERVED_LETTER_POSITION, "length": ALPHABET_LENGTH}).scalars().all()
    if taken:
        raise RuntimeError(
            "These companies already have a letter starting with R, now kept for the rectifying series: "
            + ", ".join(taken) + ". Change [invoicing.reagp] skip_letter_prefix and this check before upgrading."
        )


def upgrade() -> None:
    """Add the "sustituido" state, the link to the replaced ticket and relax the traceability uniqueness."""
    _check_reserved_letters()
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    op.add_column('invoice', sa.Column('replaces_invoice_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('invoice_replaces_invoice_id_fkey', 'invoice', 'invoice', ['replaces_invoice_id'], ['id'])
    op.create_index(op.f('ix_invoice_replaces_invoice_id'), 'invoice', ['replaces_invoice_id'], unique=False)
    op.drop_constraint(CONSTRAINT, 'invoice', type_='check')
    op.create_check_constraint(CONSTRAINT, 'invoice', f"status IN ({_quoted(NEW_STATUSES)})")
    op.drop_index('uq_invoice_traceability_number', table_name='invoice')
    op.create_index('uq_invoice_traceability_number', 'invoice', ['traceability_number'], unique=True,
                    postgresql_where=sa.text(NEW_TRACEABILITY_WHERE))
    op.execute(_view(('borrador', 'anulada', 'convertido', 'rectificada', 'sustituido')))
    secure_public_schema(op.get_bind())  # recreated view: RLS and Supabase grants


def downgrade() -> None:
    """Drop the new data; fails while documents use the new state or share a traceability number."""
    op.execute("DROP VIEW IF EXISTS invoice_balance")
    op.drop_index('uq_invoice_traceability_number', table_name='invoice')
    op.create_index('uq_invoice_traceability_number', 'invoice', ['traceability_number'], unique=True,
                    postgresql_where=sa.text(OLD_TRACEABILITY_WHERE))
    op.drop_constraint(CONSTRAINT, 'invoice', type_='check')
    op.create_check_constraint(CONSTRAINT, 'invoice', f"status IN ({_quoted(OLD_STATUSES)})")
    op.drop_index(op.f('ix_invoice_replaces_invoice_id'), table_name='invoice')
    op.drop_constraint('invoice_replaces_invoice_id_fkey', 'invoice', type_='foreignkey')
    op.drop_column('invoice', 'replaces_invoice_id')
    op.execute(_view(('borrador', 'anulada', 'convertido', 'rectificada')))
    secure_public_schema(op.get_bind())
