"""Helpers for the tests of the notes agent tools."""

import uuid
from datetime import datetime

from el_setero_manolo_app import models as m
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm.services.agents import note_tools

from tests.utils.factories import make_voice_note


def start_execution(session, transcript="Nota de prueba", dry_run=False, **note_overrides):
    """Insert a voice note being processed and an open execution of the notes agent; return (note, execution)."""
    note = make_voice_note(session, transcript=transcript, processing_status="procesando", **note_overrides)
    execution = m.AgentExecution(
        agent_name=settings.note_agent.agent_name, started_at=datetime.now(), interaction_id=note.id,
        input={"dry_run": dry_run}, tool_calls=[], status="error", model="test",
    )
    session.add(execution)
    session.commit()
    return note, execution


def run_tool(session, execution, tool, reasoning=None, **tool_input):
    """Call one tool of the notes agent with JSON-like input (ids as strings) and return its result."""
    payload = {key: str(value) if isinstance(value, uuid.UUID) else value for key, value in tool_input.items()}
    return note_tools.execute(session, execution.id, tool, payload, reasoning)


def actions(session, execution):
    """Return the agent_action rows of an execution, oldest first."""
    return list(session.query(m.AgentAction).filter_by(execution_id=execution.id).order_by(m.AgentAction.created_at))
