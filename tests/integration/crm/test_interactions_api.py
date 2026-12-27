"""Tests for the interactions endpoints."""

import uuid

from tests.utils.factories import make_company, make_contact, make_interaction


class TestInteractions:
    """Tests for /api/interactions."""

    def test_0_create_manual_records_author(self, client, session):
        """A manual interaction is signed with the user's email and waits for the notes agent."""
        company = make_company(session)
        response = client.post("/api/interactions", json={
            "company_id": str(company.id), "type": "Llamada", "summary": "Llamada de seguimiento"})
        assert response.status_code == 201
        body = response.json()
        assert body["created_by"] == "laura@example.com"
        assert body["source"] == "manual"
        assert body["processing_status"] == "pendiente"

    def test_1_manual_can_skip_the_agent(self, client, session, monkeypatch):
        """With note_agent.process_manual off a manual interaction is stored as processed."""
        from el_setero_manolo_app.config import settings

        monkeypatch.setitem(settings.note_agent.as_dict(), "process_manual", False)
        response = client.post("/api/interactions", json={
            "company_id": str(make_company(session).id), "type": "Llamada", "summary": "Sin novedades"})
        assert response.json()["processing_status"] == "procesada"

    def test_2_contact_of_another_company_is_rejected(self, client, session):
        """The contact must belong to the chosen company."""
        a, b = make_company(session, "A"), make_company(session, "B")
        contact = make_contact(session, b)
        response = client.post("/api/interactions", json={
            "company_id": str(a.id), "contact_id": str(contact.id), "type": "Llamada", "summary": "x"})
        assert response.status_code == 422

    def test_3_filters(self, client, session):
        """Listing filters by company, type and processing status; newest first."""
        a, b = make_company(session, "A"), make_company(session, "B")
        make_interaction(session, a, type="Llamada", summary="uno")
        make_interaction(session, a, type="WhatsApp", summary="dos", processing_status="pendiente")
        make_interaction(session, b, summary="tres")
        summaries = lambda **p: sorted(i["summary"] for i in client.get("/api/interactions", params=p).json()["items"])
        assert summaries(company_id=str(a.id)) == ["dos", "uno"]
        assert summaries(type="WhatsApp") == ["dos"]
        assert summaries(processing_status="pendiente") == ["dos"]
        assert summaries(search="tre") == ["tres"]

    def test_4_assign_company_to_unassigned_note(self, client, session):
        """PATCH links an unassigned voice note to a company."""
        company = make_company(session)
        note = make_interaction(session, None, source="nota_de_voz", summary=None,
                                transcript="hola", processing_status="pendiente")
        unassigned = client.get("/api/interactions", params={"unassigned": True}).json()
        assert unassigned["total"] == 1
        response = client.patch(f"/api/interactions/{note.id}", json={"company_id": str(company.id)})
        assert response.status_code == 200
        assert response.json()["company"]["name"] == company.name
        assert client.get("/api/interactions", params={"unassigned": True}).json()["total"] == 0

    def test_5_contact_implies_company(self, client, session):
        """Assigning only a contact fills in the company of that contact."""
        company = make_company(session)
        contact = make_contact(session, company)
        note = make_interaction(session, None, source="nota_de_voz", summary=None, transcript="hola")
        response = client.patch(f"/api/interactions/{note.id}", json={"contact_id": str(contact.id)})
        assert response.json()["company_id"] == str(company.id)

    def test_6_missing_interaction_is_404(self, client):
        """An unknown id returns 404."""
        assert client.get(f"/api/interactions/{uuid.uuid4()}").status_code == 404

    def test_7_every_field_can_be_edited(self, client, session):
        """Editing changes the texts, date, type and incident mark, and keeps the agent's status and the source."""
        note = make_interaction(session, make_company(session), source="nota_de_voz", summary=None,
                                transcript="quiere voletus", processing_status="procesada")
        changes = {"transcript": "quiere boletus", "summary": "Pide boletus", "notes": "Llamar antes", "type": "Llamada",
                   "direction": "Entrante", "occurred_at": "2026-12-01T10:30:00", "is_incident": True}
        body = client.patch(f"/api/interactions/{note.id}", json=changes).json()
        assert {k: body[k] for k in changes} == changes
        assert (body["source"], body["processing_status"]) == ("nota_de_voz", "procesada")

    def test_8_text_cannot_be_emptied(self, client, session):
        """An interaction keeps some text: its summary or its transcript."""
        item = make_interaction(session, make_company(session), summary="uno")
        assert client.patch(f"/api/interactions/{item.id}", json={"summary": None}).status_code == 422
        assert client.get(f"/api/interactions/{item.id}").json()["summary"] == "uno"


class TestPrivateContactInteractions:
    """Tests for interactions with a contact that has no company."""

    def test_0_created_with_only_a_contact(self, client):
        """A private contact is enough; the interaction is listed under them and is not unassigned."""
        contact = client.post("/api/contacts", json={"first_name": "Carla"}).json()
        response = client.post("/api/interactions", json={
            "contact_id": contact["id"], "type": "Llamada", "summary": "Pregunta por boletus"})
        assert response.status_code == 201, response.text
        assert response.json()["company_id"] is None
        mine = client.get("/api/interactions", params={"contact_id": contact["id"]}).json()
        assert mine["total"] == 1
        assert client.get("/api/interactions", params={"unassigned": True}).json()["total"] == 0

    def test_1_somebody_is_mandatory(self, client):
        """Without company nor contact the interaction is refused."""
        response = client.post("/api/interactions", json={"type": "Llamada", "summary": "x"})
        assert response.status_code == 422
