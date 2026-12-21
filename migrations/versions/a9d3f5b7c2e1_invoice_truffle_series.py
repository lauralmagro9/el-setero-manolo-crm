"""invoice: truffle series ("Trufa"), issued by the SL and numbered L-0001

Adds the "Trufa" value to the invoice type of invoices and of their counters. Company letters starting
with L are now skipped (L-0001 is the truffle series), so no company may hold one yet.

Revision ID: a9d3f5b7c2e1
Revises: e5b8c2d0a4f7
Create Date: 2026-12-21 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app.security import secure_public_schema


# revision identifiers, used by Alembic.
revision: str = 'a9d3f5b7c2e1'
down_revision: Union[str, Sequence[str], None] = 'e5b8c2d0a4f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = 'ck_invoicetype'
TABLES = ('invoice', 'invoice_counter')
OLD_TYPES = ('VDA', 'Agrario', 'Empresa')
NEW_TYPES = OLD_TYPES + ('Trufa',)
# With [invoicing.reagp] company_letters = A..Z, letters starting with L are the 12th (L), 38th (LL)...
RESERVED_LETTER_POSITION, ALPHABET_LENGTH = 12, 26


def _quoted(values: tuple[str, ...]) -> str:
    """Return the values as a SQL list of string literals."""
    return ", ".join("'" + v + "'" for v in values)


def _check_reserved_letters() -> None:
    """Stop when a company already holds a letter now kept for the truffle series (L, LL...)."""
    taken = op.get_bind().execute(sa.text(
        "SELECT name FROM company WHERE receipt_series IS NOT NULL "
        "AND (receipt_series - :position) % :length = 0 AND receipt_series >= :position"
    ), {"position": RESERVED_LETTER_POSITION, "length": ALPHABET_LENGTH}).scalars().all()
    if taken:
        raise RuntimeError(
            "These companies already have a letter starting with L, now kept for the truffle series: "
            + ", ".join(taken) + ". Change [invoicing.series] Trufa and this check before upgrading."
        )


def _set_types(types: tuple[str, ...]) -> None:
    """Replace the CHECK of the invoice type of every table that has it."""
    for table in TABLES:
        op.drop_constraint(CONSTRAINT, table, type_='check')
        op.create_check_constraint(CONSTRAINT, table, f"invoice_type IN ({_quoted(types)})")


def upgrade() -> None:
    """Allow the "Trufa" series."""
    _check_reserved_letters()
    _set_types(NEW_TYPES)
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Remove the "Trufa" series; fails while a document or counter uses it."""
    _set_types(OLD_TYPES)
    secure_public_schema(op.get_bind())
