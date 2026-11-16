"""Endpoint to upload a voice note: it is transcribed and saved as a pending interaction."""

import uuid
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile, status
from sqlalchemy.orm import Session

from .... import enums as e
from .... import schemas as s
from ....config import settings
from ...services import interactions as interactions_svc
from ...services.agents import runner
from ..auth import AuthUser, current_user
from ..deps import get_db
from ..utils import transcribe_upload

router = APIRouter(prefix="/voice-notes", tags=["voice-notes"])


@router.post("", response_model=s.InteractionOut, status_code=status.HTTP_201_CREATED)
def upload_voice_note(
    request: Request,
    background: BackgroundTasks,
    audio: UploadFile = File(...),
    company_id: uuid.UUID | None = Form(None),
    contact_id: uuid.UUID | None = Form(None),
    type: e.InteractionType = Form(e.InteractionType(settings.voice_notes.default_interaction_type)),
    occurred_at: datetime | None = Form(None),
    db: Session = Depends(get_db),
    user: AuthUser = Depends(current_user),
):
    """Transcribe the audio with Groq and store the transcript as a pending interaction.

    The order agent then processes the note in the background. The audio is never written to disk
    or to the database. If the transcription fails nothing is created (502), so the client can keep
    the recording and retry.
    """
    text = transcribe_upload(audio)
    interaction = interactions_svc.create_voice_note(
        db, transcript=text, created_by=user.email, company_id=company_id,
        contact_id=contact_id, type=type, occurred_at=occurred_at,
    )
    # The answer goes out now; the order agent reads the note afterwards
    background.add_task(runner.process_voice_note_in_background, request.app.state.engine, interaction.id)
    return interaction
