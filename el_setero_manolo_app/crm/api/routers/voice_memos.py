"""Endpoints of voice memos: personal notes kept outside the CRM and exported once a day."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from .... import enums as e
from .... import models as m
from .... import schemas as s
from ...services import deletion
from ...services import voice_memos as svc
from ..auth import AuthUser, current_user
from ..deps import PageParams, get_db
from ..utils import transcribe_upload

router = APIRouter(prefix="/voice-memos", tags=["voice-memos"])


@router.post("", response_model=s.VoiceMemoOut, status_code=status.HTTP_201_CREATED)
def upload_voice_memo(
    audio: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: AuthUser = Depends(current_user),
):
    """Transcribe the audio with Groq and store the transcript as a pending memo.

    Unlike a CRM voice note it creates no interaction and wakes no agent. The audio is never kept;
    if the transcription fails nothing is created (502), so the client can keep the recording.
    """
    text = transcribe_upload(audio)
    return svc.create_voice_memo(db, transcript=text, created_by=user.email)


@router.get("", response_model=s.Page[s.VoiceMemoOut])
def list_voice_memos(
    export_status: e.MemoExportStatus | None = None,
    recorded_from: date | None = None,
    recorded_before: date | None = None,
    paging: PageParams = Depends(),
    db: Session = Depends(get_db),
):
    """List memos, newest first.

    `?export_status=pendiente` gives what the daily task still has to pick up. `recorded_from`
    (included) and `recorded_before` (excluded) are days, used to split today's memos from older ones.
    """
    items, total = svc.list_voice_memos(
        db, export_status=export_status, recorded_from=recorded_from, recorded_before=recorded_before,
        page=paging.page, page_size=paging.page_size,
    )
    return s.Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/mark-exported", response_model=list[s.VoiceMemoOut])
def mark_voice_memos_exported(data: s.VoiceMemoMarkExported, db: Session = Depends(get_db)):
    """Mark memos as exported once the daily task has published them."""
    return svc.mark_exported(db, data.ids)


@router.delete("/{memo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_voice_memo(memo_id: uuid.UUID, db: Session = Depends(get_db)):
    """Delete a memo (soft delete: it disappears from the app but stays in the database)."""
    deletion.delete_record(db, m.VoiceMemo, memo_id)
