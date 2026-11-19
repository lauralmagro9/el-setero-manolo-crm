"""article.merged: the article was published by merging it into an existing post

Revision ID: a8c4e1f7b2d3
Revises: d2e6a8b4c1f7
Create Date: 2026-11-19 09:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app.config import settings


# revision identifiers, used by Alembic.
revision: str = 'a8c4e1f7b2d3'
down_revision: Union[str, Sequence[str], None] = 'd2e6a8b4c1f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = settings.workspace.schema


def upgrade() -> None:
    """Add the merged flag (false for every article published so far)."""
    op.add_column(
        'article',
        sa.Column('merged', sa.Boolean(), nullable=False, server_default=sa.false()),
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Drop the merged flag."""
    op.drop_column('article', 'merged', schema=SCHEMA)
