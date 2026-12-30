"""customer status "Por contactar"

Companies (and private customers) on the radar that nobody has talked to yet.

Revision ID: a4c9e1f7b2d5
Revises: e7b4f2a9d1c8
Create Date: 2026-12-30 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a4c9e1f7b2d5'
down_revision: Union[str, Sequence[str], None] = 'e7b4f2a9d1c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = 'ck_customerstatus'
NEW_STATUS = 'Por contactar'
OLD_STATUSES = (
    'Contactado', 'Nada interesado', 'Poco interesado', 'Interesado', 'Muy interesado', 'Cliente', 'Perdido',
)


def _allow(table: str, statuses: Sequence[str]) -> None:
    """Recreate the CHECK of `table`.customer_status for `statuses`."""
    allowed = ', '.join(f"'{status}'" for status in statuses)
    op.execute(f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {CONSTRAINT}')
    op.execute(f'ALTER TABLE {table} ADD CONSTRAINT {CONSTRAINT} CHECK (customer_status IN ({allowed}))')


def upgrade() -> None:
    """Allow the new status on companies and contacts."""
    for table in ('company', 'contact'):
        _allow(table, (NEW_STATUS, *OLD_STATUSES))


def downgrade() -> None:
    """Remove the status: whoever has it goes to "Contactado", the first of the old ones."""
    for table in ('company', 'contact'):
        op.execute(f"UPDATE {table} SET customer_status = 'Contactado' WHERE customer_status = '{NEW_STATUS}'")
        _allow(table, OLD_STATUSES)
