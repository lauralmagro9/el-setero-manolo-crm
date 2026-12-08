"""payment terms of companies, due dates of the existing documents and the "cobro_vencido" alert

Revision ID: e9a5c3d7f2b8
Revises: d8f4b2c6e1a7
Create Date: 2026-12-04 14:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'e9a5c3d7f2b8'
down_revision: Union[str, Sequence[str], None] = 'd8f4b2c6e1a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ALERT_CONSTRAINT = 'ck_alerttype'
NEW_ALERT = 'cobro_vencido'
# Values of [invoicing.payments] when this revision was written (days to pay)
COMPANY_TERMS_DAYS, INDIVIDUAL_TERMS_DAYS = 30, 0


def _alert_check(values: list[str]) -> str:
    """Return the CHECK expression restricting alert.type to `values`."""
    quoted = ", ".join("'" + v + "'" for v in values)
    return f"type IN ({quoted})"


def upgrade() -> None:
    """Add the payment terms, fill the missing due dates and allow the new alert type."""
    op.add_column('company', sa.Column('payment_terms_days', sa.Integer(), nullable=True))
    op.add_column('company', sa.Column('preferred_payment_method', enum_column(e.PaymentMethod), nullable=True))
    op.execute(f"""
        UPDATE invoice SET due_date = issue_date + CASE WHEN company_id IS NULL
            THEN {INDIVIDUAL_TERMS_DAYS} ELSE {COMPANY_TERMS_DAYS} END
        WHERE due_date IS NULL AND issue_date IS NOT NULL
    """)
    op.drop_constraint(ALERT_CONSTRAINT, 'alert', type_='check')
    op.create_check_constraint(ALERT_CONSTRAINT, 'alert', _alert_check([t.value for t in e.AlertType]))


def downgrade() -> None:
    """Drop the payment terms and the new alert type (the due dates are kept)."""
    op.execute(f"DELETE FROM alert WHERE type = '{NEW_ALERT}'")
    op.drop_constraint(ALERT_CONSTRAINT, 'alert', type_='check')
    op.create_check_constraint(
        ALERT_CONSTRAINT, 'alert', _alert_check([t.value for t in e.AlertType if t.value != NEW_ALERT]),
    )
    op.drop_column('company', 'preferred_payment_method')
    op.drop_column('company', 'payment_terms_days')
