"""Endpoints of the communication preferences: how and about what each contact wants the regular updates."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from .... import schemas as s
from ...services import communications as svc
from ..deps import get_db

router = APIRouter(tags=["communications"])


@router.get("/communication-options", response_model=s.CommunicationOptionsOut)
def options():
    """Return the families, frequencies and consent rule configured for the preferences."""
    return svc.options()


@router.get("/contacts/{contact_id}/communication-preferences", response_model=list[s.CommunicationPreferenceOut])
def list_preferences(contact_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return the preferences of a contact."""
    return svc.list_preferences(db, contact_id)


@router.post(
    "/contacts/{contact_id}/communication-preferences",
    response_model=s.CommunicationPreferenceOut, status_code=status.HTTP_201_CREATED,
)
def create_preference(contact_id: uuid.UUID, data: s.CommunicationPreferenceIn, db: Session = Depends(get_db)):
    """Create the preference of a contact for one channel."""
    return svc.create_preference(db, contact_id, data)


@router.patch("/communication-preferences/{preference_id}", response_model=s.CommunicationPreferenceOut)
def update_preference(preference_id: uuid.UUID, data: s.CommunicationPreferenceUpdate, db: Session = Depends(get_db)):
    """Change a preference (only the fields sent)."""
    return svc.update_preference(db, preference_id, data)


@router.delete("/communication-preferences/{preference_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_preference(preference_id: uuid.UUID, db: Session = Depends(get_db)):
    """Delete a preference entered by mistake."""
    svc.delete_preference(db, preference_id)
