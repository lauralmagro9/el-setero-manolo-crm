"""Business logic for the communication preferences: who wants the regular updates of what there is.

Each contact has at most one preference per channel (WhatsApp, correo) saying from when, how often and
about which product families they want to hear. An active preference needs the way to reach them
(a phone for WhatsApp, an email for correo) and, when [communications] require_consent is on, the date
and the way they agreed. A contact that asks to stop keeps the preference with status 'baja'.
"""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...config import settings
from . import deletion
from .errors import ConflictError, InvalidReferenceError, NotFoundError

# What a contact needs to be reached through each channel: (attribute of Contact, what to call it)
CHANNEL_ADDRESS = {
    e.CommunicationChannel.WHATSAPP: ("phone", "un teléfono"),
    e.CommunicationChannel.EMAIL: ("email", "un correo"),
}


def options() -> s.CommunicationOptionsOut:
    """Return the configurable values a preference can take."""
    cfg = settings.communications
    return s.CommunicationOptionsOut(
        families=list(settings.inventory.product_families),
        frequencies=list(cfg.frequencies.as_dict()),
        default_frequency=cfg.default_frequency,
        require_consent=cfg.require_consent,
    )


def list_preferences(session: Session, contact_id: uuid.UUID) -> list[m.CommunicationPreference]:
    """Return the preferences of a contact ordered by channel."""
    query = select(m.CommunicationPreference).where(m.CommunicationPreference.contact_id == contact_id)
    return list(session.scalars(query.order_by(m.CommunicationPreference.channel)))


def get_preference(session: Session, preference_id: uuid.UUID) -> m.CommunicationPreference:
    """Return a preference or raise NotFoundError."""
    preference = session.get(m.CommunicationPreference, preference_id)
    if preference is None:
        raise NotFoundError("Preferencia de comunicación no encontrada")
    return preference


def _check_active(contact: m.Contact, preference: m.CommunicationPreference) -> None:
    """Raise when an active preference cannot be used: no address for its channel or no consent."""
    if preference.status != e.PreferenceStatus.ACTIVE:
        return
    attribute, what = CHANNEL_ADDRESS[preference.channel]
    if not getattr(contact, attribute):
        raise InvalidReferenceError(f"Para escribirle por {preference.channel} el contacto necesita {what}")
    if settings.communications.require_consent and (preference.consent_at is None or preference.consent_source is None):
        raise InvalidReferenceError(
            "Falta el consentimiento: indica cuándo y cómo aceptó recibir los mensajes, o déjala en pausa"
        )


def _save(session: Session) -> None:
    """Commit, turning a second preference of the same contact and channel into ConflictError."""
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError("Ese contacto ya tiene una preferencia para ese canal") from exc


def create_preference(
    session: Session,
    contact_id: uuid.UUID,
    data: s.CommunicationPreferenceIn,
    *,
    source_interaction_id: uuid.UUID | None = None,
    created_by_agent: bool = False,
) -> m.CommunicationPreference:
    """Create the preference of a contact for one channel."""
    contact = session.get(m.Contact, contact_id)
    if contact is None:
        raise InvalidReferenceError("Contacto no encontrado")
    preference = m.CommunicationPreference(
        contact_id=contact_id, source_interaction_id=source_interaction_id, created_by_agent=created_by_agent,
        **data.model_dump(),
    )
    _check_active(contact, preference)
    session.add(preference)
    _save(session)
    return preference


def update_preference(
    session: Session, preference_id: uuid.UUID, data: s.CommunicationPreferenceUpdate
) -> m.CommunicationPreference:
    """Apply the fields sent in `data` to a preference."""
    preference = get_preference(session, preference_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(preference, key, value)
    try:
        _check_active(preference.contact, preference)
    except InvalidReferenceError:
        session.rollback()
        raise
    _save(session)
    return preference


def delete_preference(session: Session, preference_id: uuid.UUID) -> None:
    """Soft-delete a preference entered by mistake (to stop writing to someone, set it to 'baja')."""
    deletion.delete_record(session, m.CommunicationPreference, preference_id)


def wants(preference: m.CommunicationPreference, family: str | None) -> bool:
    """Return whether a preference covers `family` (no interests = every family; None = any message)."""
    return family is None or not preference.interests or family in preference.interests


def active_preferences(
    session: Session,
    on: date,
    family: str | None = None,
    channel: e.CommunicationChannel | None = None,
) -> list[m.CommunicationPreference]:
    """Return the active preferences that apply on `on`, optionally only for one family and channel."""
    query = select(m.CommunicationPreference).where(
        m.CommunicationPreference.status == e.PreferenceStatus.ACTIVE,
        (m.CommunicationPreference.starts_on.is_(None)) | (m.CommunicationPreference.starts_on <= on),
    )
    if channel is not None:
        query = query.where(m.CommunicationPreference.channel == channel)
    return [p for p in session.scalars(query.order_by(m.CommunicationPreference.created_at)) if wants(p, family)]
