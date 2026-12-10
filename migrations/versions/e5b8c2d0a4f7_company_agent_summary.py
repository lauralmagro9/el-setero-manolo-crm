"""company: automatic summary written by the notes agent

Revision ID: e5b8c2d0a4f7
Revises: d4a7f1c9b3e6
Create Date: 2026-12-10 09:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app.security import secure_public_schema


# revision identifiers, used by Alembic.
revision: str = 'e5b8c2d0a4f7'
down_revision: Union[str, Sequence[str], None] = 'd4a7f1c9b3e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the summary the notes agent keeps up to date for each company."""
    op.add_column('company', sa.Column('agent_summary', sa.Text(), nullable=True))
    op.add_column('company', sa.Column('agent_summary_at', sa.DateTime(), nullable=True))
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Drop the automatic summary."""
    op.drop_column('company', 'agent_summary_at')
    op.drop_column('company', 'agent_summary')
