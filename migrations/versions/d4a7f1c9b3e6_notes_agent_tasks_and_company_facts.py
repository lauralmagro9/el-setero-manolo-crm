"""notes agent: tasks, company facts, agent actions and proposals

- interaction: 'requiere_respuesta' processing status, is_incident, agent_question, agent_answer
- company, contact: pending_review (created by the agent, not yet confirmed)
- new tables: task, company_fact, agent_action, agent_proposal

Revision ID: d4a7f1c9b3e6
Revises: c3f7a9d2e5b8
Create Date: 2026-12-09 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from el_setero_manolo_app import enums as e
from el_setero_manolo_app.security import secure_public_schema
from el_setero_manolo_app.utils import enum_column


# revision identifiers, used by Alembic.
revision: str = 'd4a7f1c9b3e6'
down_revision: Union[str, Sequence[str], None] = 'c3f7a9d2e5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STATUS_CONSTRAINT = 'ck_processingstatus'


def _processing_status_check(values: list[str]) -> str:
    """Return the CHECK expression restricting interaction.processing_status to `values`."""
    quoted = ", ".join("'" + v + "'" for v in values)
    return f"processing_status IN ({quoted})"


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
    """Add the new columns and tables (existing rows get false / empty values)."""
    op.drop_constraint(STATUS_CONSTRAINT, 'interaction', type_='check')
    op.create_check_constraint(
        STATUS_CONSTRAINT, 'interaction', _processing_status_check([s.value for s in e.ProcessingStatus]),
    )
    op.add_column('interaction', sa.Column('is_incident', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('interaction', sa.Column('agent_question', sa.JSON(), nullable=True))
    op.add_column('interaction', sa.Column('agent_answer', sa.Text(), nullable=True))
    op.add_column('company', sa.Column('pending_review', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('contact', sa.Column('pending_review', sa.Boolean(), nullable=False, server_default=sa.false()))

    op.create_table(
        'task',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('kind', enum_column(e.TaskKind), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('status', enum_column(e.TaskStatus), nullable=False),
        sa.Column('company_id', sa.Uuid(), nullable=True),
        sa.Column('contact_id', sa.Uuid(), nullable=True),
        sa.Column('order_id', sa.Uuid(), nullable=True),
        sa.Column('invoice_id', sa.Uuid(), nullable=True),
        sa.Column('interaction_id', sa.Uuid(), nullable=True),
        sa.Column('created_by_agent', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('closed_reason', enum_column(e.TaskCloseReason), nullable=True),
        sa.Column('dedupe_key', sa.String(length=200), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            'company_id IS NOT NULL OR contact_id IS NOT NULL OR order_id IS NOT NULL OR invoice_id IS NOT NULL',
            name='ck_task_has_subject',
        ),
        sa.ForeignKeyConstraint(['company_id'], ['company.id']),
        sa.ForeignKeyConstraint(['contact_id'], ['contact.id']),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id']),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoice.id']),
        sa.ForeignKeyConstraint(['interaction_id'], ['interaction.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_task_due_date'), 'task', ['due_date'], unique=False)
    op.create_index(op.f('ix_task_status'), 'task', ['status'], unique=False)
    op.create_index(op.f('ix_task_company_id'), 'task', ['company_id'], unique=False)
    op.create_index(op.f('ix_task_order_id'), 'task', ['order_id'], unique=False)
    op.create_index(op.f('ix_task_invoice_id'), 'task', ['invoice_id'], unique=False)
    op.create_index('uq_task_dedupe_key', 'task', ['dedupe_key'], unique=True,
                    postgresql_where=sa.text('deleted_at IS NULL'))

    op.create_table(
        'company_fact',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('company_id', sa.Uuid(), nullable=False),
        sa.Column('topic', sa.String(length=100), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('source_interaction_id', sa.Uuid(), nullable=True),
        sa.Column('created_by_agent', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('seen_at', sa.DateTime(), nullable=True),
        sa.Column('archived_at', sa.DateTime(), nullable=True),
        sa.Column('replaced_by_id', sa.Uuid(), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['company_id'], ['company.id']),
        sa.ForeignKeyConstraint(['source_interaction_id'], ['interaction.id']),
        sa.ForeignKeyConstraint(['replaced_by_id'], ['company_fact.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_company_fact_active', 'company_fact', ['company_id'], unique=False,
                    postgresql_where=sa.text('archived_at IS NULL AND deleted_at IS NULL'))

    op.create_table(
        'agent_action',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('execution_id', sa.Uuid(), nullable=False),
        sa.Column('interaction_id', sa.Uuid(), nullable=True),
        sa.Column('tool', sa.String(length=100), nullable=False),
        sa.Column('input', sa.JSON(), nullable=False),
        sa.Column('result', sa.JSON(), nullable=True),
        sa.Column('reasoning', sa.Text(), nullable=True),
        sa.Column('target_table', sa.String(length=100), nullable=True),
        sa.Column('target_id', sa.Uuid(), nullable=True),
        sa.Column('dry_run', sa.Boolean(), nullable=False, server_default=sa.false()),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['execution_id'], ['agent_execution.id']),
        sa.ForeignKeyConstraint(['interaction_id'], ['interaction.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_agent_action_execution_id'), 'agent_action', ['execution_id'], unique=False)
    op.create_index(op.f('ix_agent_action_interaction_id'), 'agent_action', ['interaction_id'], unique=False)

    op.create_table(
        'agent_proposal',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('execution_id', sa.Uuid(), nullable=False),
        sa.Column('interaction_id', sa.Uuid(), nullable=True),
        sa.Column('tool', sa.String(length=100), nullable=False),
        sa.Column('input', sa.JSON(), nullable=False),
        sa.Column('reasoning', sa.Text(), nullable=True),
        sa.Column('status', enum_column(e.ProposalStatus), nullable=False),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.Column('resolved_by', sa.String(length=100), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['execution_id'], ['agent_execution.id']),
        sa.ForeignKeyConstraint(['interaction_id'], ['interaction.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_agent_proposal_status'), 'agent_proposal', ['status'], unique=False)
    secure_public_schema(op.get_bind())


def downgrade() -> None:
    """Drop the new tables and columns; notes waiting for an answer go back to 'pendiente'."""
    op.drop_table('agent_proposal')
    op.drop_table('agent_action')
    op.drop_table('company_fact')
    op.drop_table('task')
    op.drop_column('contact', 'pending_review')
    op.drop_column('company', 'pending_review')
    op.drop_column('interaction', 'agent_answer')
    op.drop_column('interaction', 'agent_question')
    op.drop_column('interaction', 'is_incident')
    op.execute(
        f"UPDATE interaction SET processing_status = '{e.ProcessingStatus.PENDING.value}' "
        f"WHERE processing_status = '{e.ProcessingStatus.NEEDS_ANSWER.value}'"
    )
    op.drop_constraint(STATUS_CONSTRAINT, 'interaction', type_='check')
    op.create_check_constraint(
        STATUS_CONSTRAINT, 'interaction',
        _processing_status_check([s.value for s in e.ProcessingStatus if s != e.ProcessingStatus.NEEDS_ANSWER]),
    )
