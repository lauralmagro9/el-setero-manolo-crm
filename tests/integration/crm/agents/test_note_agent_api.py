"""Tests for the runs of the notes agent through the API: claim, tools, finish, release and answers."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from el_setero_manolo_app import models as m

from tests.utils.factories import make_company, make_contact, make_interaction, make_order, make_product, make_voice_note

API = "/api/note-agent"


def claim(client, **params) -> list[dict]:
    """Claim notes through the API and return them."""
    response = client.post(f"{API}/claim", params=params)
    assert response.status_code == 200, response.text
    return response.json()["notes"]


def tool(client, note, tool_name, reasoning=None, **tool_input) -> dict:
    """Call a tool for a claimed note through the API and return its result."""
    response = client.post(f"{API}/executions/{note['execution_id']}/tools/{tool_name}",
                           json={"input": tool_input, "reasoning": reasoning})
    assert response.status_code == 200, response.text
    return response.json()


def finish(client, note, summary="Hecho") -> dict:
    """Finish a claimed note through the API and return the final state."""
    response = client.post(f"{API}/executions/{note['execution_id']}/finish", json={"summary": summary})
    assert response.status_code == 200, response.text
    return response.json()


def alerts(session) -> list[m.Alert]:
    """Return every alert, oldest first."""
    return list(session.scalars(select(m.Alert).order_by(m.Alert.created_at)))


class TestClaim:
    """Tests for POST /api/note-agent/claim."""

    def test_0_pending_voice_notes_are_claimed_once(self, client, session):
        """Pending voice notes are claimed oldest first and moved to 'procesando'; a second claim gets nothing."""
        old = make_voice_note(session, transcript="vieja", occurred_at=datetime.now() - timedelta(hours=2))
        new = make_voice_note(session, transcript="nueva")
        make_interaction(session, make_company(session))  # a manual interaction is never claimed
        notes = claim(client)
        assert [n["interaction_id"] for n in notes] == [str(old.id), str(new.id)]
        assert claim(client) == []
        session.refresh(old)
        assert old.processing_status == "procesando"

    def test_1_limit_is_respected(self, client, session):
        """Only `limit` notes are claimed."""
        for _ in range(3):
            make_voice_note(session)
        assert len(claim(client, limit=2)) == 2

    def test_2_context_names_the_assigned_customer_without_contact_data(self, client, session):
        """The note comes with the date, a calendar and the assigned customer, but no phone."""
        company = make_company(session, "Casa Pepe", phone="+34950000000")
        contact = make_contact(session, company, "Juan", phone="+34600000000")
        make_voice_note(session, company_id=company.id, contact_id=contact.id)
        [note] = claim(client)
        assert (note["company"]["name"], note["contact"]["name"]) == ("Casa Pepe", "Juan")
        assert note["weekday"] in note["calendar"]
        assert "+34" not in str(note)

    def test_3_answered_note_comes_back_with_its_answer(self, client, session):
        """A note waiting for an answer is claimed only once the user answered."""
        note = make_voice_note(session, processing_status="requiere_respuesta",
                               agent_question={"question": "¿Cuál Pepe?", "options": []})
        assert claim(client) == []
        assert client.post(f"{API}/notes/{note.id}/answer", json={"answer": "Casa Pepe"}).status_code == 200
        [claimed] = claim(client)
        assert (claimed["question"]["question"], claimed["answer"]) == ("¿Cuál Pepe?", "Casa Pepe")


class TestRun:
    """Tests for a whole run: tool calls and POST .../finish."""

    def test_0_processed_note_raises_its_alert(self, client, session):
        """A finished note is 'procesada', its run is correct and an alert shows the summary."""
        company = make_company(session, "Casa Pepe")
        make_voice_note(session, transcript="He llamado a Casa Pepe, están muy interesados")
        [note] = claim(client)
        found = tool(client, note, "find_customer", text="Casa Pepe")
        assert found["candidates"][0]["company_id"] == str(company.id)
        tool(client, note, "record_interaction", company_id=str(company.id), type="Llamada", direction="Saliente",
             summary="Muy interesados")
        tool(client, note, "set_customer_status", company_id=str(company.id), status="Muy interesado")
        result = finish(client, note, "Casa Pepe pasa a Muy interesado")
        assert (result["processing_status"], result["execution_status"]) == ("procesada", "correcta")
        assert [a.message for a in alerts(session)] == ["Nota procesada: Casa Pepe pasa a Muy interesado"]

    def test_1_question_leaves_the_note_waiting(self, client, session):
        """A note where the agent asked something ends 'requiere_respuesta' with an alert showing the question."""
        make_voice_note(session)
        [note] = claim(client)
        tool(client, note, "ask_user", question="¿Casa Pepe o Bar Pepe?", options=["Casa Pepe", "Bar Pepe"])
        assert finish(client, note)["processing_status"] == "requiere_respuesta"
        [alert] = alerts(session)
        assert alert.type == "nota_en_revision" and "Bar Pepe" in alert.message

    def test_2_answering_marks_the_question_alert_as_read(self, client, session):
        """The user's answer is stored and the alert with the question is marked as read."""
        voice_note = make_voice_note(session)
        [note] = claim(client)
        tool(client, note, "ask_user", question="¿Cuál?")
        finish(client, note)
        body = client.post(f"{API}/notes/{voice_note.id}/answer", json={"answer": "La primera"}).json()
        assert body["agent_answer"] == "La primera"
        session.expire_all()
        assert alerts(session)[0].read_at is not None

    def test_3_proposal_makes_the_run_need_review(self, client, session):
        """A run that left a proposal ends 'requiere_revisión'; the user applies it through the API."""
        order = make_order(session, make_company(session), make_product(session))
        make_voice_note(session)
        [note] = claim(client)
        proposal = tool(client, note, "set_order_status", order_id=str(order.id), status="Cancelado")
        assert finish(client, note)["execution_status"] == "requiere_revisión"
        assert client.post(f"{API}/proposals/{proposal['proposal_id']}/apply").status_code == 204
        session.refresh(order)
        assert order.status == "Cancelado"

    def test_4_dry_run_gives_the_note_back(self, client, session):
        """A dry run writes nothing and the note is pending again after finishing, without alerts."""
        voice_note = make_voice_note(session)
        [note] = claim(client, dry_run=True)
        assert tool(client, note, "create_company", name="Bar Nuevo")["dry_run"] is True
        assert finish(client, note)["processing_status"] == "pendiente"
        assert session.scalars(select(m.Company)).all() == [] and alerts(session) == []
        session.refresh(voice_note)
        assert voice_note.processing_status == "pendiente"

    def test_5_finished_run_accepts_no_more_calls(self, client, session):
        """After finishing, a tool call or a second finish is refused."""
        make_voice_note(session)
        [note] = claim(client)
        finish(client, note)
        response = client.post(f"{API}/executions/{note['execution_id']}/tools/find_product", json={"input": {"text": "x"}})
        assert response.status_code == 409
        assert client.post(f"{API}/executions/{note['execution_id']}/finish", json={"summary": "x"}).status_code == 409

    def test_6_tools_are_listed(self, client):
        """GET /tools lists every tool with its schema."""
        names = {t["name"] for t in client.get(f"{API}/tools").json()}
        assert {"find_customer", "create_order", "ask_user"} <= names


class TestRelease:
    """Tests for POST .../release and the release of stale runs."""

    def test_0_untouched_note_goes_back(self, client, session):
        """A run that changed nothing gives the note back as pending."""
        voice_note = make_voice_note(session)
        [note] = claim(client)
        tool(client, note, "find_product", text="boletus")
        response = client.post(f"{API}/executions/{note['execution_id']}/release", json={"reason": "Error"})
        assert response.json()["processing_status"] == "pendiente"
        assert [n["interaction_id"] for n in claim(client)] == [str(voice_note.id)]

    def test_1_changed_note_cannot_be_released(self, client, session):
        """Once the run changed the CRM it must be finished instead."""
        company = make_company(session)
        make_voice_note(session)
        [note] = claim(client)
        tool(client, note, "add_fact", company_id=str(company.id), topic="Pago", text="Bizum")
        assert client.post(f"{API}/executions/{note['execution_id']}/release", json={}).status_code == 409

    def test_2_stale_runs_are_released_by_the_next_claim(self, client, session):
        """A run left open too long gives its untouched note back; one that wrote is closed with an alert."""
        company = make_company(session)
        untouched, changed = make_voice_note(session, transcript="a"), make_voice_note(session, transcript="b")
        first, second = claim(client)
        tool(client, second, "add_fact", company_id=str(company.id), topic="Pago", text="Bizum")
        for execution in session.scalars(select(m.AgentExecution)):
            execution.started_at = datetime.now() - timedelta(days=1)
        session.commit()
        response = client.post(f"{API}/claim").json()
        assert response["released_stale"] == 2
        assert [n["interaction_id"] for n in response["notes"]] == [str(untouched.id)]
        session.refresh(changed)
        assert changed.processing_status == "procesada"
        assert [a.type for a in alerts(session)] == ["nota_en_revision"]


class TestManualInteractions:
    """Tests for interactions typed by hand going through the notes agent."""

    def _typed(self, client, session, summary, notes=None):
        """Create an interaction by hand through the API and return its company."""
        company = make_company(session, name="Casa Pepe")
        response = client.post("/api/interactions", json={
            "company_id": str(company.id), "type": "Llamada", "direction": "Saliente", "summary": summary, "notes": notes})
        assert response.status_code == 201, response.text
        return company

    def test_0_claimed_with_what_was_typed(self, client, session):
        """The agent receives the summary and notes as text, plus the type, direction and company already filled in."""
        company = self._typed(client, session, "Quiere 3 kg de boletus", "Para el viernes")
        [note] = claim(client)
        assert note["source"] == "manual"
        assert note["transcript"] == "Quiere 3 kg de boletus\nPara el viernes"
        assert note["typed_by_hand"]["type"] == "Llamada"
        assert note["company"]["id"] == str(company.id)

    def test_1_typed_text_is_not_rewritten(self, client, session):
        """record_interaction on a typed interaction only sets the incident mark."""
        self._typed(client, session, "El shiitake llegó blando")
        [note] = claim(client)
        tool(client, note, "record_interaction", type="Otro", summary="Otro resumen", is_incident=True)
        interaction = session.get(m.Interaction, uuid.UUID(note["interaction_id"]))
        session.refresh(interaction)
        assert interaction.summary == "El shiitake llegó blando"
        assert interaction.type == "Llamada"
        assert interaction.is_incident

    def test_2_nothing_done_raises_no_notice(self, client, session):
        """A typed interaction the agent leaves as it is ends processed without a "nota procesada" alert."""
        self._typed(client, session, "Sin novedades")
        [note] = claim(client)
        assert finish(client, note)["processing_status"] == "procesada"
        assert alerts(session) == []

    def test_3_work_done_raises_a_notice(self, client, session):
        """When the agent does something with a typed interaction, the usual notice is raised."""
        company = self._typed(client, session, "Pagan por transferencia")
        [note] = claim(client)
        tool(client, note, "add_fact", company_id=str(company.id), topic="Pago", text="Transferencia")
        finish(client, note)
        assert [a.type for a in alerts(session)] == ["nota_procesada"]
