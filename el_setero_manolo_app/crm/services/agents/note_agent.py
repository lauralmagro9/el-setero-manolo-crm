"""Runs of the notes agent: claim voice notes, hand them to whoever drives the agent, and close them.

The agent itself lives outside this module (today a scheduled Claude task that calls the API; later a
worker with the Anthropic API). One run of one note is one AgentExecution:
1. `claim_notes` moves pending notes (and the ones whose question the user answered) to 'procesando'
   atomically, so two runs never take the same note, and returns what the agent needs to read.
2. The agent calls the tools of note_tools.py with the execution id.
3. `finish_note` closes the execution: the note ends 'procesada', or 'requiere_respuesta' when the
   agent asked something; `release_note` gives the note back untouched when the run fails half way.
A dry run (`dry_run=True`) writes nothing and gives the note back as it was when it finishes.
"""

import logging
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .... import enums as e
from .... import models as m
from .... import schemas as s
from ....config import settings
from .. import alerts as alerts_svc
from ..errors import ConflictError, NotFoundError
from .utils import WEEKDAYS, calendar_hint, system_actor

logger = logging.getLogger(__name__)

MODEL_NAME = "claude-scheduled-task"


def _now() -> datetime:
    """Current time without microseconds."""
    return datetime.now().replace(microsecond=0)


def _claimable():
    """Condition of the notes the agent may take (voice notes and interactions typed by hand):
    pending, or with the user's answer to its question."""
    return (
        m.Interaction.source.in_([e.InteractionSource.VOICE_NOTE, e.InteractionSource.MANUAL])
        & or_(
            m.Interaction.processing_status == e.ProcessingStatus.PENDING,
            (m.Interaction.processing_status == e.ProcessingStatus.NEEDS_ANSWER)
            & m.Interaction.agent_answer.is_not(None),
        )
    )


def _open_executions(session: Session, interaction_id: uuid.UUID | None = None):
    """Return the unfinished executions of the notes agent (of one note when `interaction_id` is given)."""
    query = select(m.AgentExecution).where(
        m.AgentExecution.agent_name == settings.note_agent.agent_name, m.AgentExecution.finished_at.is_(None),
    )
    if interaction_id:
        query = query.where(m.AgentExecution.interaction_id == interaction_id)
    return session.scalars(query).unique().all()


def _wrote_something(session: Session, execution_id: uuid.UUID, ignore: frozenset[str] = frozenset()) -> bool:
    """True when an execution changed the CRM (a real, successful write or proposal), not counting `ignore` tools."""
    rows = session.scalars(
        select(m.AgentAction).where(m.AgentAction.execution_id == execution_id, m.AgentAction.dry_run.is_(False))
    ).all()
    return any((a.target_id is not None or "proposal_id" in (a.result or {})) and a.tool not in ignore for a in rows)


def _close_execution(execution: m.AgentExecution, status: e.AgentStatus, output: dict) -> None:
    """Mark an execution as finished with `status` and `output`."""
    execution.status, execution.output, execution.finished_at = status, output, _now()


def release_stale(session: Session) -> int:
    """Free the notes a run left 'procesando' for longer than note_agent.processing_timeout_minutes.

    A note the run had not changed goes back to how it was; one it had changed is closed as processed
    with an alert so the user checks it (running it again could repeat what was done). Return how many.
    """
    cutoff = datetime.now() - timedelta(minutes=settings.note_agent.processing_timeout_minutes)
    released = 0
    for execution in _open_executions(session):
        if execution.started_at >= cutoff:
            continue
        interaction = session.get(m.Interaction, execution.interaction_id)
        if _wrote_something(session, execution.id):
            interaction.processing_status = e.ProcessingStatus.PROCESSED
            alerts_svc.create_alert(
                session, type=e.AlertType.NOTE_NEEDS_REVIEW, severity=e.AlertSeverity.WARNING,
                message=settings.note_agent.stale_message, interaction_id=interaction.id,
                company_id=interaction.company_id, dedupe_key=f"{e.AlertType.NOTE_NEEDS_REVIEW}:execution:{execution.id}",
            )
        else:
            interaction.processing_status = execution.input.get("previous_status", e.ProcessingStatus.PENDING)
        _close_execution(execution, e.AgentStatus.ERROR, {"error": "Ejecución interrumpida: no se terminó a tiempo"})
        session.commit()
        released += 1
        logger.warning("Notes agent: note %s was stuck in 'procesando', released", interaction.id)
    return released


def _who(contact: m.Contact | None) -> str | None:
    """Return the full name of a contact."""
    return f"{contact.first_name} {contact.last_name or ''}".strip() if contact else None


def _previous_actions(session: Session, interaction_id: uuid.UUID) -> list[dict]:
    """Return what earlier (real) runs already did on a note, so a re-run does not repeat it."""
    rows = session.scalars(
        select(m.AgentAction).where(m.AgentAction.interaction_id == interaction_id, m.AgentAction.dry_run.is_(False))
        .order_by(m.AgentAction.created_at)
    ).all()
    return [{"tool": a.tool, "input": a.input, "result": a.result} for a in rows if a.target_id or "proposal_id" in (a.result or {})]


def _to_process(session: Session, interaction: m.Interaction, execution: m.AgentExecution, today: date) -> s.NoteToProcess:
    """Build what the agent receives for one claimed note (no phones or emails)."""
    return s.NoteToProcess(
        execution_id=execution.id, interaction_id=interaction.id, recorded_at=interaction.occurred_at,
        transcript=_text(interaction), source=_value(interaction.source),
        typed_by_hand=_typed_by_hand(interaction), today=today, weekday=WEEKDAYS[today.weekday()],
        calendar=calendar_hint(today, settings.note_agent.calendar_days),
        company=s.NamedRef(id=interaction.company_id, name=interaction.company.name) if interaction.company else None,
        contact=s.NamedRef(id=interaction.contact_id, name=_who(interaction.contact)) if interaction.contact else None,
        question=interaction.agent_question, answer=interaction.agent_answer,
        previous_actions=_previous_actions(session, interaction.id), dry_run=bool(execution.input.get("dry_run")),
    )


def _text(interaction: m.Interaction) -> str:
    """Return what the agent reads: the transcript of a voice note, or the summary and notes typed by hand."""
    if interaction.source == e.InteractionSource.MANUAL:
        return "\n".join(part for part in (interaction.summary, interaction.notes) if part)
    return interaction.transcript or ""


def _typed_by_hand(interaction: m.Interaction) -> dict | None:
    """Return what the user already filled in an interaction typed by hand (the agent must not rewrite it)."""
    if interaction.source != e.InteractionSource.MANUAL:
        return None
    return {"type": _value(interaction.type), "direction": _value(interaction.direction) if interaction.direction else None,
            "occurred_at": interaction.occurred_at.isoformat()}


def _value(member) -> str:
    """Return the value of an enum member (enum columns may load as plain strings)."""
    return getattr(member, "value", member)


def claim_notes(session: Session, limit: int | None = None, dry_run: bool = False) -> s.NoteAgentClaimOut:
    """Claim up to `limit` notes for the agent (oldest first) and open one execution for each.

    The notes are locked while they are moved to 'procesando' (SKIP LOCKED), so two simultaneous runs
    never take the same note. Stale runs are released first.
    """
    cfg = settings.note_agent
    limit = max(1, min(limit or cfg.claim_limit, cfg.claim_max_limit))
    with system_actor():
        released = release_stale(session)
        notes = session.scalars(
            select(m.Interaction).where(_claimable()).order_by(m.Interaction.occurred_at)
            .limit(limit).with_for_update(skip_locked=True, of=m.Interaction)
        ).unique().all()
        executions = []
        for note in notes:
            previous = note.processing_status
            note.processing_status = e.ProcessingStatus.PROCESSING
            execution = m.AgentExecution(
                agent_name=cfg.agent_name, started_at=_now(), interaction_id=note.id,
                input={"dry_run": dry_run, "previous_status": getattr(previous, "value", previous)},
                tool_calls=[], status=e.AgentStatus.ERROR, model=MODEL_NAME,
            )
            session.add(execution)
            executions.append((note, execution))
        session.commit()
    today = date.today()
    return s.NoteAgentClaimOut(
        released_stale=released, notes=[_to_process(session, note, ex, today) for note, ex in executions],
    )


def _open_execution(session: Session, execution_id: uuid.UUID) -> tuple[m.AgentExecution, m.Interaction]:
    """Return an unfinished execution of the notes agent and its note."""
    execution = session.get(m.AgentExecution, execution_id)
    if execution is None or execution.agent_name != settings.note_agent.agent_name:
        raise NotFoundError("Ejecución del agente de notas no encontrada")
    if execution.finished_at is not None:
        raise ConflictError("Esta ejecución ya ha terminado")
    return execution, session.get(m.Interaction, execution.interaction_id, populate_existing=True)


def finish_note(session: Session, execution_id: uuid.UUID, summary: str) -> s.NoteAgentFinishOut:
    """Close a run with the agent's summary.

    The note ends 'requiere_respuesta' (with an alert showing the question) when the agent asked
    something still unanswered, else 'procesada' (with a "nota procesada" alert). A dry run gives the
    note back as it was and raises no alert.
    """
    execution, interaction = _open_execution(session, execution_id)
    actions = session.scalars(select(m.AgentAction).where(m.AgentAction.execution_id == execution.id)).all()
    output = {"summary": summary, "tool_calls": len(actions)}
    with system_actor():
        if execution.input.get("dry_run"):
            interaction.processing_status = execution.input.get("previous_status", e.ProcessingStatus.PENDING)
            _close_execution(execution, e.AgentStatus.SUCCESS, {**output, "dry_run": True})
            session.commit()
            return _finish_out(interaction, execution)
        question = interaction.agent_question if interaction.agent_answer is None else None
        proposals = session.scalar(
            select(m.AgentProposal.id).where(m.AgentProposal.execution_id == execution.id).limit(1)
        )
        if question:
            interaction.processing_status = e.ProcessingStatus.NEEDS_ANSWER
            status = e.AgentStatus.NEEDS_REVIEW
        else:
            interaction.processing_status = e.ProcessingStatus.PROCESSED
            status = e.AgentStatus.NEEDS_REVIEW if proposals else e.AgentStatus.SUCCESS
        _close_execution(execution, status, output)
        session.commit()
        cfg = settings.note_agent
        if question:
            alerts_svc.create_alert(
                session, type=e.AlertType.NOTE_NEEDS_REVIEW, severity=e.AlertSeverity.WARNING,
                message=cfg.question_message.format(question=question.get("question", "")),
                interaction_id=interaction.id, company_id=interaction.company_id, data=question,
                dedupe_key=f"{e.AlertType.NOTE_NEEDS_REVIEW}:execution:{execution.id}",
            )
        elif interaction.source != e.InteractionSource.MANUAL or _wrote_something(
            session, execution.id, ignore=frozenset({"record_interaction"})
        ):
            # An interaction typed by hand only raises a notice when the agent did something with it
            alerts_svc.create_alert(
                session, type=e.AlertType.NOTE_PROCESSED, severity=e.AlertSeverity.INFO,
                message=cfg.processed_message.format(summary=summary), interaction_id=interaction.id,
                company_id=interaction.company_id,
                dedupe_key=f"{e.AlertType.NOTE_PROCESSED}:execution:{execution.id}",
            )
    return _finish_out(interaction, execution)


def _finish_out(interaction: m.Interaction, execution: m.AgentExecution) -> s.NoteAgentFinishOut:
    """Return the final state of a note and its execution."""
    return s.NoteAgentFinishOut(
        interaction_id=interaction.id, processing_status=interaction.processing_status,
        execution_status=execution.status,
    )


def release_note(session: Session, execution_id: uuid.UUID, reason: str | None = None) -> s.NoteAgentFinishOut:
    """Give a note back as it was because the run could not finish it (it will be claimed again).

    Refused when the run already changed the CRM: then it must be finished, saying what is left.
    """
    execution, interaction = _open_execution(session, execution_id)
    if _wrote_something(session, execution.id):
        raise ConflictError("Esta ejecución ya ha cambiado datos: termínala con finish explicando lo que falta")
    with system_actor():
        interaction.processing_status = execution.input.get("previous_status", e.ProcessingStatus.PENDING)
        _close_execution(execution, e.AgentStatus.ERROR, {"error": reason or "Liberada sin terminar"})
        session.commit()
    return _finish_out(interaction, execution)


def answer_question(session: Session, interaction_id: uuid.UUID, answer: str) -> m.Interaction:
    """Store the user's answer to the agent's question; the next run takes the note again."""
    interaction = session.get(m.Interaction, interaction_id)
    if interaction is None:
        raise NotFoundError("Nota no encontrada")
    if interaction.processing_status != e.ProcessingStatus.NEEDS_ANSWER or not interaction.agent_question:
        raise ConflictError("Esta nota no está esperando respuesta")
    answer = (answer or "").strip()
    if not answer:
        raise ConflictError("La respuesta está vacía")
    interaction.agent_answer = answer
    session.commit()
    alerts_svc.mark_read_for_interaction(session, interaction.id, e.AlertType.NOTE_NEEDS_REVIEW)
    return interaction
