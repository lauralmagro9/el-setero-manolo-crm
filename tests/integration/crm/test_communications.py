"""Tests for the communication preferences of the contacts."""

from datetime import date, timedelta

import pytest

from el_setero_manolo_app import schemas as s
from el_setero_manolo_app.crm.services import communications as svc
from el_setero_manolo_app.crm.services import deletion
from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services.errors import ConflictError, InvalidReferenceError

from tests.utils.factories import make_company, make_contact

TODAY = date(2026, 12, 21)
CONSENT = {"consent_at": "2026-12-01", "consent_source": "verbal"}


def _pref(**data) -> s.CommunicationPreferenceIn:
    """Return the data of a WhatsApp preference with consent, changed by `data`."""
    return s.CommunicationPreferenceIn(**{"channel": "whatsapp", **CONSENT, **data})


class TestCreatePreference:
    """Tests for communications.create_preference."""

    def test_0_defaults(self, session):
        """A new preference is active, about everything, with the default frequency and from now on."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        pref = svc.create_preference(session, contact.id, _pref())
        assert (pref.status, pref.interests, pref.frequency, pref.starts_on) == ("activa", [], "semanal", None)

    def test_1_channel_needs_an_address(self, session):
        """An active preference needs a phone for WhatsApp and an email for correo."""
        contact = make_contact(session, make_company(session))
        with pytest.raises(InvalidReferenceError, match="teléfono"):
            svc.create_preference(session, contact.id, _pref())
        with pytest.raises(InvalidReferenceError, match="correo"):
            svc.create_preference(session, contact.id, _pref(channel="correo"))

    def test_2_active_needs_consent(self, session):
        """Without consent it can only be saved paused."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        with pytest.raises(InvalidReferenceError, match="consentimiento"):
            svc.create_preference(session, contact.id, _pref(consent_at=None, consent_source=None))
        pref = svc.create_preference(session, contact.id, _pref(consent_at=None, consent_source=None, status="pausada"))
        assert pref.status == "pausada"

    def test_3_consent_can_be_turned_off(self, session, consent_not_required):
        """With require_consent off an active preference needs no consent."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        assert svc.create_preference(session, contact.id, _pref(consent_at=None, consent_source=None)).status == "activa"

    def test_4_one_per_channel(self, session):
        """A contact cannot have two preferences for the same channel, but can have one per channel."""
        contact = make_contact(session, make_company(session), phone="+34600000000", email="a@example.com")
        svc.create_preference(session, contact.id, _pref())
        with pytest.raises(ConflictError):
            svc.create_preference(session, contact.id, _pref())
        svc.create_preference(session, contact.id, _pref(channel="correo"))
        assert [p.channel for p in svc.list_preferences(session, contact.id)] == ["correo", "whatsapp"]


class TestUpdatePreference:
    """Tests for communications.update_preference."""

    def test_0_unsubscribe_keeps_the_row(self, session):
        """Setting 'baja' keeps the preference, so there is proof they asked to stop."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        pref = svc.create_preference(session, contact.id, _pref())
        svc.update_preference(session, pref.id, s.CommunicationPreferenceUpdate(status="baja"))
        assert [p.status for p in svc.list_preferences(session, contact.id)] == ["baja"]

    def test_1_invalid_change_is_not_saved(self, session):
        """Reactivating without consent is refused and leaves the preference as it was."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        pref = svc.create_preference(session, contact.id, _pref(consent_at=None, consent_source=None, status="pausada"))
        with pytest.raises(InvalidReferenceError):
            svc.update_preference(session, pref.id, s.CommunicationPreferenceUpdate(status="activa"))
        assert svc.get_preference(session, pref.id).status == "pausada"


class TestActivePreferences:
    """Tests for communications.active_preferences."""

    def test_0_start_date_status_family_and_channel(self, session):
        """Only active preferences already started, interested in the family and of the channel apply."""
        company = make_company(session)
        now = make_contact(session, company, "Ahora", phone="+34600000001")
        later = make_contact(session, company, "Luego", phone="+34600000002")
        mushrooms = make_contact(session, company, "Setas", phone="+34600000003", email="s@example.com")
        paused = make_contact(session, company, "Pausa", phone="+34600000004")
        svc.create_preference(session, now.id, _pref())
        svc.create_preference(session, later.id, _pref(starts_on=TODAY + timedelta(days=70)))
        svc.create_preference(session, mushrooms.id, _pref(channel="correo", interests=["Setas"]))
        svc.create_preference(session, paused.id, _pref(status="pausada"))

        names = lambda prefs: sorted(p.contact.first_name for p in prefs)
        assert names(svc.active_preferences(session, TODAY)) == ["Ahora", "Setas"]
        assert names(svc.active_preferences(session, TODAY + timedelta(days=70))) == ["Ahora", "Luego", "Setas"]
        assert names(svc.active_preferences(session, TODAY, family="Trufa")) == ["Ahora"]
        assert names(svc.active_preferences(session, TODAY, channel="correo")) == ["Setas"]

    def test_1_deleted_contact_takes_its_preferences(self, session):
        """Deleting a contact deletes its preferences too."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        svc.create_preference(session, contact.id, _pref())
        deletion.delete_record(session, m.Contact, contact.id, deleted_by="test")
        assert svc.active_preferences(session, TODAY) == []


class TestCommunicationsApi:
    """Tests for the communication preference endpoints."""

    def test_0_create_list_update_delete(self, client, session):
        """A preference goes through the whole API cycle."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        url = f"/api/contacts/{contact.id}/communication-preferences"
        response = client.post(url, json={"channel": "whatsapp", "interests": ["setas"], **CONSENT})
        assert response.status_code == 201 and response.json()["interests"] == ["Setas"]
        pref_id = response.json()["id"]
        patched = client.patch(f"/api/communication-preferences/{pref_id}", json={"frequency": "quincenal"})
        assert patched.status_code == 200 and patched.json()["frequency"] == "quincenal"
        assert [p["id"] for p in client.get(url).json()] == [pref_id]
        assert client.delete(f"/api/communication-preferences/{pref_id}").status_code == 204
        assert client.get(url).json() == []

    def test_1_validation_errors(self, client, session):
        """Unknown families or frequencies are 422, a missing phone is 422 and a repeated channel 409."""
        contact = make_contact(session, make_company(session), phone="+34600000000")
        url = f"/api/contacts/{contact.id}/communication-preferences"
        assert client.post(url, json={"channel": "whatsapp", "interests": ["Frutas"], **CONSENT}).status_code == 422
        assert client.post(url, json={"channel": "whatsapp", "frequency": "diaria", **CONSENT}).status_code == 422
        assert client.post(url, json={"channel": "correo", **CONSENT}).status_code == 422
        assert client.post(url, json={"channel": "whatsapp", **CONSENT}).status_code == 201
        assert client.post(url, json={"channel": "whatsapp", **CONSENT}).status_code == 409
        pref_id = client.get(url).json()[0]["id"]
        assert client.patch(f"/api/communication-preferences/{pref_id}", json={"status": None}).status_code == 422

    def test_2_options(self, client):
        """The options endpoint returns the configured families and frequencies."""
        body = client.get("/api/communication-options").json()
        assert body["families"] == ["Setas", "Trufa"] and "semanal" in body["frequencies"]
        assert body["default_frequency"] == "semanal" and body["require_consent"] is True
