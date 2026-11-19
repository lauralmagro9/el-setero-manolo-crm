"""blog articles in the workspace schema (article and article_recording tables)

Revision ID: d2e6a8b4c1f7
Revises: c3f7a9b1d5e2
Create Date: 2026-11-17 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.security import secure_workspace_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'd2e6a8b4c1f7'
down_revision: Union[str, Sequence[str], None] = 'c3f7a9b1d5e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = settings.workspace.schema


def _audit_columns() -> list[sa.Column]:
    """Return the audit and soft-delete columns every table has."""
    return [
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('modified_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.String(length=100), nullable=True),
    ]


def upgrade() -> None:
    """Create the article and article_recording tables, closed to the Supabase API roles."""
    op.create_table(
        'article',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('status', enum_column(e.ArticleStatus), nullable=False),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('published_at', sa.DateTime(), nullable=True),
        sa.Column('wp_post_id', sa.Integer(), nullable=True),
        sa.Column('wp_post_link', sa.String(length=500), nullable=True),
        sa.Column('image_data', sa.LargeBinary(), nullable=True),
        sa.Column('image_mime_type', sa.String(length=100), nullable=True),
        sa.Column('image_filename', sa.String(length=200), nullable=True),
        *_audit_columns(),
        sa.PrimaryKeyConstraint('id'),
        schema=SCHEMA,
    )
    op.create_index(op.f('ix_article_status'), 'article', ['status'], unique=False, schema=SCHEMA)
    op.create_table(
        'article_recording',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('article_id', sa.Uuid(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('recorded_at', sa.DateTime(), nullable=False),
        sa.Column('transcript', sa.Text(), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['article_id'], [f'{SCHEMA}.article.id']),
        sa.PrimaryKeyConstraint('id'),
        schema=SCHEMA,
    )
    op.create_index(
        op.f('ix_article_recording_article_id'), 'article_recording', ['article_id'], unique=False, schema=SCHEMA
    )
    secure_workspace_schema(op.get_bind())


def downgrade() -> None:
    """Drop the article tables."""
    op.drop_table('article_recording', schema=SCHEMA)
    op.drop_table('article', schema=SCHEMA)
