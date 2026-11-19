"""Endpoints of blog articles: the owner records them in the app and a daily task publishes them in WordPress."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from .... import enums as e
from .... import models as m
from .... import schemas as s
from ...services import articles as svc
from ...services import deletion
from ..auth import AuthUser, current_user
from ..deps import PageParams, get_db
from ..utils import read_image_upload, transcribe_upload

router = APIRouter(prefix="/articles", tags=["articles"])


@router.post("", response_model=s.ArticleOut, status_code=status.HTTP_201_CREATED)
def create_article(db: Session = Depends(get_db), user: AuthUser = Depends(current_user)):
    """Start an empty draft article."""
    return svc.create_article(db, created_by=user.email)


@router.get("", response_model=s.Page[s.ArticleOut])
def list_articles(
    article_status: list[e.ArticleStatus] | None = Query(None),
    published_from: date | None = None,
    published_to: date | None = None,
    search: str | None = None,
    paging: PageParams = Depends(),
    db: Session = Depends(get_db),
):
    """List articles, newest first.

    `?article_status=terminado` gives what the daily task still has to publish; the parameter can be
    repeated to accept several statuses. `published_from` / `published_to` (inclusive days) and
    `search` (text of a recording) narrow the list down.
    """
    items, total = svc.list_articles(
        db, statuses=article_status, published_from=published_from, published_to=published_to,
        search=search, page=paging.page, page_size=paging.page_size,
    )
    return s.Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/{article_id}", response_model=s.ArticleOut)
def get_article(article_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return one article with its recordings."""
    return svc.get_article(db, article_id)


@router.post("/{article_id}/recordings", response_model=s.ArticleOut, status_code=status.HTTP_201_CREATED)
def add_recording(article_id: uuid.UUID, audio: UploadFile = File(...), db: Session = Depends(get_db)):
    """Transcribe the audio with Groq and add the transcript as the article's next recording.

    The audio is never kept; if the transcription fails nothing is added (502), so the client can
    keep the recording and retry.
    """
    svc.get_article(db, article_id)  # a missing article answers 404 before paying for a transcription
    text = transcribe_upload(audio)
    return svc.add_recording(db, article_id, transcript=text)


@router.delete("/{article_id}/recordings/{recording_id}", response_model=s.ArticleOut)
def delete_recording(article_id: uuid.UUID, recording_id: uuid.UUID, db: Session = Depends(get_db)):
    """Remove one recording of a draft article."""
    return svc.delete_recording(db, article_id, recording_id)


@router.put("/{article_id}/image", response_model=s.ArticleOut)
def put_image(article_id: uuid.UUID, image: UploadFile = File(...), db: Session = Depends(get_db)):
    """Attach or replace the featured photo of a draft article (it can be uploaded before any recording)."""
    svc.get_article(db, article_id)
    data, mime_type, filename = read_image_upload(image)
    return svc.set_image(db, article_id, data=data, mime_type=mime_type, filename=filename)


@router.get("/{article_id}/image")
def get_image(article_id: uuid.UUID, db: Session = Depends(get_db)):
    """Download the photo (the app previews it and the daily task sends it to WordPress)."""
    data, mime_type, filename = svc.get_image(db, article_id)
    return Response(content=data, media_type=mime_type, headers={"Content-Disposition": f'inline; filename="{filename}"'})


@router.delete("/{article_id}/image", response_model=s.ArticleOut)
def delete_image(article_id: uuid.UUID, db: Session = Depends(get_db)):
    """Remove the photo of a draft article."""
    return svc.clear_image(db, article_id)


@router.post("/{article_id}/finish", response_model=s.ArticleOut)
def finish_article(article_id: uuid.UUID, db: Session = Depends(get_db)):
    """Mark the article as finished: from now on the daily task will pick it up."""
    return svc.finish_article(db, article_id)


@router.post("/{article_id}/reopen", response_model=s.ArticleOut)
def reopen_article(article_id: uuid.UUID, db: Session = Depends(get_db)):
    """Take a finished (not yet published) article back to draft."""
    return svc.reopen_article(db, article_id)


@router.post("/{article_id}/mark-published", response_model=s.ArticleOut)
def mark_published(article_id: uuid.UUID, data: s.ArticleMarkPublished, db: Session = Depends(get_db)):
    """Record the WordPress post created from the article (called by the daily task)."""
    return svc.mark_published(
        db, article_id, wp_post_id=data.wp_post_id, wp_post_link=data.wp_post_link, merged=data.merged,
    )


@router.delete("/{article_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_article(article_id: uuid.UUID, db: Session = Depends(get_db)):
    """Delete an article with its recordings (soft delete: it disappears from the app but stays in the database)."""
    deletion.delete_record(db, m.Article, article_id)
