"""workspace schema with the voice_memo table (personal notes, outside the CRM)

Revision ID: c3f7a9b1d5e2
Revises: b9c2e4f6a1d3
Create Date: 2026-11-16 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.security import secure_workspace_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'c3f7a9b1d5e2'
down_revision: Union[str, Sequence[str], None] = 'b9c2e4f6a1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = settings.workspace.schema


def upgrade() -> None:
    """Create the workspace schema and the voice_memo table, closed to the Supabase API roles."""
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')
    op.create_table(
        'voice_memo',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('recorded_at', sa.DateTime(), nullable=False),
        sa.Column('transcript', sa.Text(), nullable=False),
        sa.Column('export_status', enum_column(e.MemoExportStatus), nullable=False),
        sa.Column('exported_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('modified_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.String(length=100), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        schema=SCHEMA,
    )
    op.create_index(
        op.f('ix_voice_memo_export_status'), 'voice_memo', ['export_status'], unique=False, schema=SCHEMA
    )
    secure_workspace_schema(op.get_bind())


def downgrade() -> None:
    """Drop the voice_memo table and the workspace schema (only if nothing else lives in it)."""
    op.drop_table('voice_memo', schema=SCHEMA)
    op.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}"')
