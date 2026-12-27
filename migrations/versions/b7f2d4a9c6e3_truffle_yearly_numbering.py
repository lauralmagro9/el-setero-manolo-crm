"""invoice: the truffle series restarts every year (L-26-0001)

Truffle invoices were numbered L-0001 with a single counter for all years (fiscal_year 0). Each year now
has its own counter, which continues after the last invoice already issued that year. Issued invoices
keep their number.

Revision ID: b7f2d4a9c6e3
Revises: c8f1a3e5d7b2
Create Date: 2026-12-23 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b7f2d4a9c6e3'
down_revision: Union[str, Sequence[str], None] = 'c8f1a3e5d7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Replace the single counter of the truffle series with one per year."""
    op.execute(
        "INSERT INTO invoice_counter (invoice_type, series_key, fiscal_year, last_number, created_at, modified_at, created_by) "
        "SELECT invoice_type, series_key, fiscal_year, max(sequence_number), now(), now(), 'system' FROM invoice "
        "WHERE invoice_type = 'Trufa' AND series_key = '' AND fiscal_year IS NOT NULL AND sequence_number IS NOT NULL "
        "GROUP BY invoice_type, series_key, fiscal_year"
    )
    op.execute("DELETE FROM invoice_counter WHERE invoice_type = 'Trufa' AND series_key = '' AND fiscal_year = 0")


def downgrade() -> None:
    """Go back to a single counter, after the highest number issued in any year."""
    op.execute(
        "INSERT INTO invoice_counter (invoice_type, series_key, fiscal_year, last_number, created_at, modified_at, created_by) "
        "SELECT invoice_type, series_key, 0, max(last_number), now(), now(), 'system' FROM invoice_counter "
        "WHERE invoice_type = 'Trufa' AND series_key = '' GROUP BY invoice_type, series_key"
    )
    op.execute("DELETE FROM invoice_counter WHERE invoice_type = 'Trufa' AND series_key = '' AND fiscal_year <> 0")
