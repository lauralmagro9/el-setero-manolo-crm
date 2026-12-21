"""communication preferences of each contact and product families

New table communication_preference: through which channel, from when, how often and about which product
families a contact wants the regular updates, and when they agreed to receive them. New column
product.family, the group a customer can be interested in (setas, trufa...).

Revision ID: c8f1a3e5d7b2
Revises: b6e2c8f4a1d9
Create Date: 2026-12-21 13:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.security import secure_public_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'c8f1a3e5d7b2'
down_revision: Union[str, Sequence[str], None] = 'b6e2c8f4a1d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _audit_columns() -> list[sa.Column]:
    """Return the audit and soft-delete columns every table has (see models.AuditMixin)."""
    return [
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('modified_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.String(length=100), nullable=True),
    ]


def upgrade() -> None:
    """Create communication_preference and add product.family."""
    op.add_column('product', sa.Column('family', sa.String(length=50), nullable=True))
    op.create_index(op.f('ix_product_family'), 'product', ['family'])
    op.create_table(
        'communication_preference',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('contact_id', sa.Uuid(), nullable=False),
        sa.Column('channel', enum_column(e.CommunicationChannel), nullable=False),
        sa.Column('interests', sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=True),
        sa.Column('frequency', sa.String(length=30), nullable=False),
        sa.Column('status', enum_column(e.PreferenceStatus), nullable=False),
        sa.Column('consent_at', sa.Date(), nullable=True),
        sa.Column('consent_source', enum_column(e.ConsentSource), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('source_interaction_id', sa.Uuid(), nullable=True),
        sa.Column('created_by_agent', sa.Boolean(), server_default=sa.false(), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['contact_id'], ['contact.id']),
        sa.ForeignKeyConstraint(['source_interaction_id'], ['interaction.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_communication_preference_contact_id'), 'communication_preference', ['contact_id'])
    op.create_index(
        'uq_communication_preference_contact_channel', 'communication_preference', ['contact_id', 'channel'],
        unique=True, postgresql_where=sa.text('deleted_at IS NULL'),
    )
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Drop communication_preference (and every preference stored) and product.family."""
    op.drop_index('uq_communication_preference_contact_channel', table_name='communication_preference')
    op.drop_index(op.f('ix_communication_preference_contact_id'), table_name='communication_preference')
    op.drop_table('communication_preference')
    op.drop_index(op.f('ix_product_family'), table_name='product')
    op.drop_column('product', 'family')
    secure_public_schema(op.get_bind())
