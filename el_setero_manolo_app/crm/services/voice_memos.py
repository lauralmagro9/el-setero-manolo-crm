"""Business logic of voice memos: personal notes kept outside the CRM (schema `workspace`)."""

import uuid
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ...utils import paginate
from .errors import NotFoundError


def create_voice_memo(
    session: Session, *, transcript: str, created_by: str | None, recorded_at: datetime | None = None
) -> m.VoiceMemo:
    """Save a transcribed memo as pending export."""
    memo = m.VoiceMemo(
        recorded_at=recorded_at or datetime.now().replace(microsecond=0),
        transcript=transcript,
        export_status=e.MemoExportStatus.PENDING,
        created_by=created_by,
    )
    session.add(memo)
    session.commit()
    return memo


def list_voice_memos(
    session: Session,
    *,
    export_status: e.MemoExportStatus | None,
    page: int,
    page_size: int,
    recorded_from: date | None = None,
    recorded_before: date | None = None,
) -> tuple[list[m.VoiceMemo], int]:
    """Return one page of memos, newest first.

    Optional filters: export status, recorded from a day on (included) and recorded before a day
    (excluded), so "today" and "older" never overlap.
    """
    query = select(m.VoiceMemo).order_by(m.VoiceMemo.recorded_at.desc())
    if export_status is not None:
        query = query.where(m.VoiceMemo.export_status == export_status)
    if recorded_from is not None:
        query = query.where(m.VoiceMemo.recorded_at >= datetime.combine(recorded_from, time.min))
    if recorded_before is not None:
        query = query.where(m.VoiceMemo.recorded_at < datetime.combine(recorded_before, time.min))
    return paginate(session, query, page, page_size)


def mark_exported(session: Session, ids: list[uuid.UUID]) -> list[m.VoiceMemo]:
    """Mark memos as exported (already exported ones keep their date).

    Raises NotFoundError, changing nothing, if any id does not exist.
    """
    unique_ids = list(dict.fromkeys(ids))
    memos = list(session.scalars(select(m.VoiceMemo).where(m.VoiceMemo.id.in_(unique_ids))).unique().all())
    missing = set(unique_ids) - {memo.id for memo in memos}
    if missing:
        raise NotFoundError(f"Notas de voz no encontradas: {', '.join(sorted(str(i) for i in missing))}")
    now = datetime.now().replace(microsecond=0)
    for memo in memos:
        if memo.export_status != e.MemoExportStatus.EXPORTED:
            memo.export_status = e.MemoExportStatus.EXPORTED
            memo.exported_at = now
    session.commit()
    return memos
