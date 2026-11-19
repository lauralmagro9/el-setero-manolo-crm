"""Business logic of blog articles: recordings and a photo while drafting, then hand-over to the daily task."""

import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ...utils import paginate
from .errors import ConflictError, NotFoundError


def _now() -> datetime:
    """Current local time without microseconds, as the other (naive) datetime columns store it."""
    return datetime.now().replace(microsecond=0)


def get_article(session: Session, article_id: uuid.UUID) -> m.Article:
    """Return the article, or raise NotFoundError."""
    article = session.get(m.Article, article_id)
    if article is None:
        raise NotFoundError("Artículo no encontrado")
    return article


def _get_draft(session: Session, article_id: uuid.UUID) -> m.Article:
    """Return the article if it can still be edited (draft); raise ConflictError otherwise."""
    article = get_article(session, article_id)
    if article.status != e.ArticleStatus.DRAFT:
        raise ConflictError(f"El artículo ya está {article.status.value}: solo se edita mientras es un borrador")
    return article


def create_article(session: Session, *, created_by: str | None) -> m.Article:
    """Create an empty draft article."""
    article = m.Article(status=e.ArticleStatus.DRAFT, created_by=created_by)
    session.add(article)
    session.commit()
    return article


def list_articles(
    session: Session,
    *,
    statuses: list[e.ArticleStatus] | None,
    page: int,
    page_size: int,
    published_from: date | None = None,
    published_to: date | None = None,
    search: str | None = None,
) -> tuple[list[m.Article], int]:
    """Return one page of articles, newest first.

    Optional filters: any of the given statuses, publication date range (both days included) and
    text found in any recording. Published articles are ordered by publication date.
    """
    order = m.Article.published_at.desc() if statuses == [e.ArticleStatus.PUBLISHED] else m.Article.created_at.desc()
    query = select(m.Article).order_by(order)
    if statuses:
        query = query.where(m.Article.status.in_(statuses))
    if published_from is not None:
        query = query.where(m.Article.published_at >= datetime.combine(published_from, time.min))
    if published_to is not None:
        query = query.where(m.Article.published_at < datetime.combine(published_to + timedelta(days=1), time.min))
    if search and search.strip():
        like = f"%{search.strip()}%"
        query = query.where(
            select(m.ArticleRecording.id)
            .where(m.ArticleRecording.article_id == m.Article.id, m.ArticleRecording.transcript.ilike(like))
            .exists()
        )
    return paginate(session, query, page, page_size)


def add_recording(session: Session, article_id: uuid.UUID, *, transcript: str) -> m.Article:
    """Append a transcribed recording at the end of a draft article."""
    article = _get_draft(session, article_id)
    last = session.scalar(
        select(func.max(m.ArticleRecording.position)).where(m.ArticleRecording.article_id == article.id)
    )
    session.add(m.ArticleRecording(
        article_id=article.id, position=(last or 0) + 1, recorded_at=_now(), transcript=transcript,
    ))
    session.commit()
    session.refresh(article)
    return article


def delete_recording(session: Session, article_id: uuid.UUID, recording_id: uuid.UUID) -> m.Article:
    """Remove one recording of a draft article (soft delete)."""
    article = _get_draft(session, article_id)
    recording = session.scalar(
        select(m.ArticleRecording).where(
            m.ArticleRecording.id == recording_id, m.ArticleRecording.article_id == article.id
        )
    )
    if recording is None:
        raise NotFoundError("Grabación no encontrada")
    recording.deleted_at = _now()
    session.commit()
    session.refresh(article)
    return article


def set_image(session: Session, article_id: uuid.UUID, *, data: bytes, mime_type: str, filename: str) -> m.Article:
    """Attach (or replace) the featured photo of a draft article."""
    article = _get_draft(session, article_id)
    article.image_data = data
    article.image_mime_type = mime_type
    article.image_filename = filename
    session.commit()
    return article


def clear_image(session: Session, article_id: uuid.UUID) -> m.Article:
    """Remove the photo of a draft article."""
    article = _get_draft(session, article_id)
    article.image_data = None
    article.image_mime_type = None
    article.image_filename = None
    session.commit()
    return article


def get_image(session: Session, article_id: uuid.UUID) -> tuple[bytes, str, str]:
    """Return (bytes, MIME type, file name) of the photo; raise NotFoundError when there is none."""
    article = get_article(session, article_id)
    if not article.has_image or article.image_data is None:
        raise NotFoundError("El artículo no tiene foto")
    return article.image_data, article.image_mime_type, article.image_filename or "foto"


def finish_article(session: Session, article_id: uuid.UUID) -> m.Article:
    """Hand a draft over to the daily task. It needs at least one recording."""
    article = _get_draft(session, article_id)
    if not article.recordings:
        raise ConflictError("Graba al menos un audio antes de terminar el artículo")
    article.status = e.ArticleStatus.FINISHED
    article.finished_at = _now()
    session.commit()
    return article


def reopen_article(session: Session, article_id: uuid.UUID) -> m.Article:
    """Take a finished article back to draft, as long as the daily task has not published it."""
    article = get_article(session, article_id)
    if article.status != e.ArticleStatus.FINISHED:
        raise ConflictError("Solo se puede reabrir un artículo terminado que aún no se ha publicado")
    article.status = e.ArticleStatus.DRAFT
    article.finished_at = None
    session.commit()
    return article


def mark_published(
    session: Session, article_id: uuid.UUID, *, wp_post_id: int, wp_post_link: str, merged: bool = False,
) -> m.Article:
    """Record that the article reached WordPress and drop its photo (it lives in WordPress now).

    Reporting the same article twice keeps the first answer.
    """
    article = get_article(session, article_id)
    if article.status == e.ArticleStatus.PUBLISHED:
        return article
    if article.status != e.ArticleStatus.FINISHED:
        raise ConflictError("Solo se puede marcar como publicado un artículo terminado")
    article.status = e.ArticleStatus.PUBLISHED
    article.published_at = _now()
    article.wp_post_id = wp_post_id
    article.wp_post_link = wp_post_link
    article.merged = merged
    article.image_data = None
    article.image_mime_type = None
    session.commit()
    return article
