"""customer and supplier status on contacts

Revision ID: e2b7c4a9f1d3
Revises: c1a7e4b9d2f6
Create Date: 2026-11-30 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e2b7c4a9f1d3'
down_revision: Union[str, Sequence[str], None] = 'c1a7e4b9d2f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# column -> (check constraint, allowed values at the time of this revision)
STATUSES = {
    'customer_status': ('ck_customerstatus', (
        'Contactado', 'Nada interesado', 'Poco interesado', 'Interesado', 'Muy interesado', 'Cliente', 'Perdido')),
    'supplier_status': ('ck_supplierstatus', ('Contactado', 'Activo', 'Inactivo')),
}


def upgrade() -> None:
    """Add both statuses to contact, filled with those of each contact's company."""
    for column, (constraint, values) in STATUSES.items():
        op.add_column('contact', sa.Column(column, sa.String(length=40), nullable=True))
        allowed = ', '.join(f"'{v}'" for v in values)
        op.create_check_constraint(constraint, 'contact', f'{column} IN ({allowed})')
    op.execute("""
        UPDATE contact SET customer_status = company.customer_status, supplier_status = company.supplier_status
        FROM company WHERE company.id = contact.company_id
    """)


def downgrade() -> None:
    """Drop the contact statuses (the company keeps its own)."""
    for column, (constraint, _) in STATUSES.items():
        op.drop_constraint(constraint, 'contact', type_='check')
        op.drop_column('contact', column)
