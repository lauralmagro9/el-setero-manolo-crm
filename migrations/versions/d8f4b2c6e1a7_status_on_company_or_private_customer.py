"""commercial status only on companies and private customers; status history; fiscal data of private customers

Revision ID: d8f4b2c6e1a7
Revises: c7e3a1f9b2d4
Create Date: 2026-12-04 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app.security import secure_public_schema


# revision identifiers, used by Alembic.
revision: str = 'd8f4b2c6e1a7'
down_revision: Union[str, Sequence[str], None] = 'c7e3a1f9b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# How far along each status is: a company without status takes the furthest one among its contacts
CUSTOMER_RANK = {
    'Contactado': 0, 'Nada interesado': 1, 'Poco interesado': 2, 'Interesado': 3, 'Muy interesado': 4,
    'Perdido': 5, 'Cliente': 6,
}
SUPPLIER_RANK = {'Contactado': 0, 'Inactivo': 1, 'Activo': 2}
CONSTRAINT = 'ck_contact_status_only_private'


def _rank(column: str, ranks: dict[str, int]) -> str:
    """SQL CASE giving the rank of `column`."""
    whens = " ".join(f"WHEN '{value}' THEN {rank}" for value, rank in ranks.items())
    return f"CASE {column} {whens} END"


def upgrade() -> None:
    """Move the statuses of company contacts to their company and start the status history."""
    for column, ranks in (('customer_status', CUSTOMER_RANK), ('supplier_status', SUPPLIER_RANK)):
        op.execute(f"""
            UPDATE company SET {column} = (
                SELECT ct.{column} FROM contact ct
                WHERE ct.company_id = company.id AND ct.{column} IS NOT NULL AND ct.deleted_at IS NULL
                ORDER BY {_rank('ct.' + column, ranks)} DESC LIMIT 1
            )
            WHERE {column} IS NULL
        """)
    op.execute("UPDATE contact SET customer_status = NULL, supplier_status = NULL WHERE company_id IS NOT NULL")
    op.create_check_constraint(
        CONSTRAINT, 'contact', 'company_id IS NULL OR (customer_status IS NULL AND supplier_status IS NULL)',
    )
    op.add_column('contact', sa.Column('tax_id', sa.String(length=30), nullable=True))
    op.add_column('contact', sa.Column('billing_address', sa.String(length=300), nullable=True))
    op.create_table(
        'status_change',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('company_id', sa.Uuid(), nullable=True),
        sa.Column('contact_id', sa.Uuid(), nullable=True),
        sa.Column('field', sa.String(length=40), nullable=False),
        sa.Column('old_value', sa.String(length=40), nullable=True),
        sa.Column('new_value', sa.String(length=40), nullable=True),
        sa.Column('changed_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('modified_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['company.id']),
        sa.ForeignKeyConstraint(['contact_id'], ['contact.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_status_change_company_id'), 'status_change', ['company_id'], unique=False)
    op.create_index(op.f('ix_status_change_contact_id'), 'status_change', ['contact_id'], unique=False)
    op.create_index(op.f('ix_status_change_changed_at'), 'status_change', ['changed_at'], unique=False)
    # Starting point of the history: the current status of each company and private customer
    for table, owner, where in (
        ('company', 'company_id', ''),
        ('contact', 'contact_id', 'AND company_id IS NULL'),
    ):
        for column in ('customer_status', 'supplier_status'):
            op.execute(f"""
                INSERT INTO status_change (id, {owner}, field, old_value, new_value, changed_at,
                                           created_at, modified_at, created_by)
                SELECT gen_random_uuid(), id, '{column}', NULL, {column}, modified_at, now(), now(), 'migration'
                FROM {table} WHERE {column} IS NOT NULL AND deleted_at IS NULL {where}
            """)
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Drop the history and copy each company's statuses back to its contacts."""
    op.drop_table('status_change')
    op.drop_column('contact', 'billing_address')
    op.drop_column('contact', 'tax_id')
    op.drop_constraint(CONSTRAINT, 'contact', type_='check')
    op.execute("""
        UPDATE contact SET customer_status = company.customer_status, supplier_status = company.supplier_status
        FROM company WHERE company.id = contact.company_id
    """)
