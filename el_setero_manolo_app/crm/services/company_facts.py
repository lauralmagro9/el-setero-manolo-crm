"""Business logic for the "Lo que hay que saber" block of a company.

The block is organic: a company only has the topics that came up when talking to it, and a topic is
free text. To keep the names consistent across customers, a new fact reuses the spelling of a topic
already used anywhere in the CRM when it is the same one written differently ("reparto" -> "Reparto").
A fact that changes is not edited in place by the agent: the old one is archived and points to the new one.
"""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import models as m
from ...config import settings
from .agents.utils import normalize_text
from .errors import InvalidReferenceError, NotFoundError


def _now() -> datetime:
    """Current time without microseconds."""
    return datetime.now().replace(microsecond=0)


def list_facts(session: Session, company_id: uuid.UUID, include_archived: bool = False) -> list[m.CompanyFact]:
    """Return the facts of a company ordered by topic and position (active ones only by default)."""
    query = select(m.CompanyFact).where(m.CompanyFact.company_id == company_id)
    if not include_archived:
        query = query.where(m.CompanyFact.archived_at.is_(None))
    return list(session.scalars(query.order_by(m.CompanyFact.topic, m.CompanyFact.position, m.CompanyFact.created_at)))


def get_fact(session: Session, fact_id: uuid.UUID) -> m.CompanyFact:
    """Return a fact or raise NotFoundError."""
    fact = session.get(m.CompanyFact, fact_id)
    if fact is None:
        raise NotFoundError("Dato no encontrado")
    return fact


def known_topics(session: Session) -> list[str]:
    """Return the topics in use in the CRM plus the suggested ones, without repeating the same topic."""
    used = session.scalars(
        select(m.CompanyFact.topic).where(m.CompanyFact.archived_at.is_(None)).distinct()
    ).all()
    topics: dict[str, str] = {}
    for topic in [*settings.note_agent.suggested_topics, *sorted(used)]:
        topics.setdefault(normalize_text(topic), topic)
    return list(topics.values())


def canonical_topic(session: Session, topic: str) -> str:
    """Return `topic` with the spelling already used in the CRM when it is the same topic, else as given."""
    topic = " ".join((topic or "").split())
    if not topic:
        raise InvalidReferenceError("El dato necesita un apartado")
    wanted = normalize_text(topic)
    return next((known for known in known_topics(session) if normalize_text(known) == wanted), topic)


def _next_position(session: Session, company_id: uuid.UUID, topic: str) -> int:
    """Return the position after the last active fact of `topic` in a company."""
    last = session.scalar(
        select(func.max(m.CompanyFact.position)).where(
            m.CompanyFact.company_id == company_id, m.CompanyFact.topic == topic,
            m.CompanyFact.archived_at.is_(None),
        )
    )
    return 0 if last is None else last + 1


def _clean_text(text: str) -> str:
    """Return the text of a fact stripped, or raise when it is empty."""
    text = (text or "").strip()
    if not text:
        raise InvalidReferenceError("El dato está vacío")
    return text


def add_fact(
    session: Session,
    company_id: uuid.UUID,
    topic: str,
    text: str,
    *,
    source_interaction_id: uuid.UUID | None = None,
    created_by_agent: bool = False,
) -> m.CompanyFact:
    """Add a fact under `topic` (an existing one or a new one) at the end of that topic."""
    if session.get(m.Company, company_id) is None:
        raise InvalidReferenceError("Empresa no encontrada")
    topic = canonical_topic(session, topic)
    fact = m.CompanyFact(
        company_id=company_id, topic=topic, text=_clean_text(text),
        position=_next_position(session, company_id, topic), source_interaction_id=source_interaction_id,
        created_by_agent=created_by_agent, seen_at=None if created_by_agent else _now(),
    )
    session.add(fact)
    session.commit()
    return fact


def replace_fact(
    session: Session,
    fact_id: uuid.UUID,
    text: str,
    *,
    source_interaction_id: uuid.UUID | None = None,
    created_by_agent: bool = False,
) -> m.CompanyFact:
    """Replace an active fact by a new one in the same topic and place; the old one is archived."""
    old = get_fact(session, fact_id)
    if old.archived_at is not None:
        raise InvalidReferenceError("Ese dato ya está archivado")
    new = m.CompanyFact(
        company_id=old.company_id, topic=old.topic, position=old.position, text=_clean_text(text),
        source_interaction_id=source_interaction_id, created_by_agent=created_by_agent,
        seen_at=None if created_by_agent else _now(),
    )
    session.add(new)
    session.flush()
    old.archived_at, old.replaced_by_id = _now(), new.id
    session.commit()
    return new


def archive_fact(session: Session, fact_id: uuid.UUID) -> m.CompanyFact:
    """Archive a fact that is no longer true (it stays visible among the archived ones)."""
    fact = get_fact(session, fact_id)
    if fact.archived_at is None:
        fact.archived_at = _now()
        session.commit()
    return fact


def edit_fact(session: Session, fact_id: uuid.UUID, *, text: str | None = None, topic: str | None = None) -> m.CompanyFact:
    """Change the text or the topic of a fact by hand (no history is kept for manual edits)."""
    fact = get_fact(session, fact_id)
    if text is not None:
        fact.text = _clean_text(text)
    if topic is not None and topic != fact.topic:
        fact.topic = canonical_topic(session, topic)
        fact.position = _next_position(session, fact.company_id, fact.topic)
    fact.seen_at = fact.seen_at or _now()
    session.commit()
    return fact


def mark_seen(session: Session, company_id: uuid.UUID) -> int:
    """Mark the new facts of a company as seen (they stop showing as "nuevo"); return how many."""
    facts = session.scalars(
        select(m.CompanyFact).where(m.CompanyFact.company_id == company_id, m.CompanyFact.seen_at.is_(None))
    ).all()
    for fact in facts:
        fact.seen_at = _now()
    session.commit()
    return len(facts)
