"""Tests for the endpoints the user reviews the notes agent with: tasks, facts, proposals, actions and review marks."""

from datetime import date

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import company_facts as facts_svc
from el_setero_manolo_app.crm.services import tasks as tasks_svc

from tests.utils.factories import make_company, make_contact, make_order, make_product
from tests.utils.note_agent import run_tool, start_execution


class TestTasksApi:
    """Tests for /api/tasks."""

    def test_0_create_list_and_close(self, client, session):
        """A manual task is listed while pending, and disappears once done."""
        company = make_company(session)
        response = client.post("/api/tasks", json={"title": "Llamar", "company_id": str(company.id), "due_date": "2026-12-20"})
        assert response.status_code == 201, response.text
        task_id = response.json()["id"]
        listed = client.get("/api/tasks").json()
        assert [t["id"] for t in listed["items"]] == [task_id]
        assert listed["items"][0]["company"]["name"] == company.name
        assert client.post(f"/api/tasks/{task_id}/done").json()["status"] == "hecha"
        assert client.get("/api/tasks").json()["total"] == 0

    def test_1_dismiss_and_reopen(self, client, session):
        """An ignored task can be put back to pending."""
        task = tasks_svc.create_task(session, title="Reponer", company_id=make_company(session).id)
        assert client.post(f"/api/tasks/{task.id}/dismiss").json()["closed_reason"] == "ignorada"
        assert client.post(f"/api/tasks/{task.id}/reopen").json()["status"] == "pendiente"

    def test_2_task_needs_a_subject(self, client):
        """A task tied to nothing is refused."""
        assert client.post("/api/tasks", json={"title": "Suelta"}).status_code == 422

    def test_3_list_up_to_a_day(self, client, session):
        """due_until leaves out the tasks due after that day."""
        company = make_company(session)
        tasks_svc.create_task(session, title="Esta semana", company_id=company.id, due_date=date(2026, 12, 23))
        tasks_svc.create_task(session, title="Más adelante", company_id=company.id, due_date=date(2027, 1, 5))
        listed = client.get("/api/tasks", params={"due_until": "2026-12-27"}).json()
        assert [t["title"] for t in listed["items"]] == ["Esta semana"]


class TestFactsApi:
    """Tests for the "Lo que hay que saber" endpoints."""

    def test_0_add_edit_archive(self, client, session):
        """Facts are added, edited and archived; archived ones only show when asked for."""
        company = make_company(session)
        url = f"/api/companies/{company.id}/facts"
        fact = client.post(url, json={"topic": "Reparto", "text": "Martes"}).json()
        assert client.patch(f"/api/facts/{fact['id']}", json={"text": "Jueves"}).json()["text"] == "Jueves"
        body = client.get(url).json()
        assert [f["text"] for f in body["facts"]] == ["Jueves"]
        assert "Reparto" in body["known_topics"]
        client.post(f"/api/facts/{fact['id']}/archive")
        assert client.get(url).json()["facts"] == []
        assert len(client.get(url, params={"include_archived": True}).json()["facts"]) == 1

    def test_1_new_facts_are_marked_seen(self, client, session):
        """Facts written by the agent stay "new" until the user sees them."""
        company = make_company(session)
        facts_svc.add_fact(session, company.id, "Pago", "Transferencia", created_by_agent=True)
        url = f"/api/companies/{company.id}/facts"
        assert client.get(url).json()["facts"][0]["seen_at"] is None
        assert client.post(f"{url}/seen").status_code == 204
        assert client.get(url).json()["facts"][0]["seen_at"] is not None


class TestReviewApi:
    """Tests for proposals, actions of a note and the review marks."""

    def test_0_pending_proposals_are_described(self, client, session):
        """A pending proposal is listed with a readable sentence and disappears once applied."""
        order = make_order(session, make_company(session, name="Casa Pepe"), make_product(session))
        _, execution = start_execution(session)
        run_tool(session, execution, "set_order_status", order_id=order.id, status="Cancelado")
        proposals = client.get("/api/note-agent/proposals").json()
        assert len(proposals) == 1
        assert "Casa Pepe" in proposals[0]["description"] and "Cancelado" in proposals[0]["description"]
        assert client.post(f"/api/note-agent/proposals/{proposals[0]['id']}/apply").status_code == 204
        assert client.get("/api/note-agent/proposals").json() == []

    def test_1_actions_of_a_note(self, client, session):
        """The actions the agent did with a note are listed in order."""
        note, execution = start_execution(session)
        company = make_company(session)
        run_tool(session, execution, "add_fact", company_id=company.id, topic="Pago", text="Bizum")
        actions = client.get(f"/api/note-agent/notes/{note.id}/actions").json()
        assert [a["tool"] for a in actions] == ["add_fact"]

    def test_2_confirm_reviewed(self, client, session):
        """Companies and contacts created by the agent can be confirmed."""
        company = make_company(session, pending_review=True)
        contact = make_contact(session, company, pending_review=True)
        assert client.get(f"/api/companies/{company.id}").json()["pending_review"] is True
        assert client.post(f"/api/companies/{company.id}/reviewed").status_code == 204
        assert client.post(f"/api/contacts/{contact.id}/reviewed").status_code == 204
        session.expire_all()
        assert not session.get(m.Company, company.id).pending_review
        assert not session.get(m.Contact, contact.id).pending_review
