"""Tests for the tools of the notes agent (validation, levels, logging and each tool's effect)."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from el_setero_manolo_app import enums as e
from el_setero_manolo_app import models as m
from el_setero_manolo_app.config import settings
from el_setero_manolo_app.crm.services.agents import note_tools
from el_setero_manolo_app.crm.services.errors import ConflictError

from tests.utils.factories import make_company, make_contact, make_order, make_product
from tests.utils.note_agent import actions, run_tool, start_execution


def all_of(session, model) -> list:
    """Return every row of `model`."""
    return list(session.scalars(select(model)).unique())


class TestExecute:
    """Tests for note_tools.execute: validation, logging, limits and dry runs."""

    def test_0_every_call_is_logged_with_its_reasoning(self, session):
        """A read call returns its result and leaves one agent_action with input and reasoning."""
        make_company(session, "Casa Pepe")
        _, execution = start_execution(session)
        result = run_tool(session, execution, "find_customer", reasoning="La nota nombra a Casa Pepe", text="casa pepe")
        assert result["candidates"][0]["company_name"] == "Casa Pepe"
        [action] = actions(session, execution)
        assert (action.tool, action.input, action.reasoning) == ("find_customer", {"text": "casa pepe"}, "La nota nombra a Casa Pepe")

    def test_1_invalid_input_is_an_error_and_writes_nothing(self, session):
        """Unknown fields or wrong types come back as an error; nothing is created."""
        _, execution = start_execution(session)
        result = run_tool(session, execution, "create_company", name="X", invented_field=1)
        assert result["error"] == "Datos no válidos"
        assert all_of(session, m.Company) == []
        assert len(actions(session, execution)) == 1

    def test_2_unknown_tool_is_an_error(self, session):
        """A tool that does not exist (e.g. issuing an invoice) cannot be called."""
        _, execution = start_execution(session)
        assert "error" in run_tool(session, execution, "create_invoice", order_id=str(uuid.uuid4()))

    def test_3_call_limit(self, session, monkeypatch):
        """Past [note_agent] max_tool_calls_per_note every call is refused."""
        monkeypatch.setitem(settings.note_agent.as_dict(), "max_tool_calls_per_note", 1)
        _, execution = start_execution(session)
        run_tool(session, execution, "find_product", text="boletus")
        assert "máximo" in run_tool(session, execution, "find_product", text="boletus")["error"]

    def test_4_note_must_be_in_process(self, session):
        """Once the note is no longer 'procesando' (or the execution finished) the call is refused."""
        note, execution = start_execution(session)
        note.processing_status = e.ProcessingStatus.PROCESSED
        session.commit()
        with pytest.raises(ConflictError):
            run_tool(session, execution, "find_product", text="boletus")

    def test_5_dry_run_reads_but_does_not_write(self, session):
        """In a dry run reads work, writes are only recorded."""
        _, execution = start_execution(session, dry_run=True)
        result = run_tool(session, execution, "create_company", name="Bar Nuevo")
        assert result["would_run"] == "create_company"
        assert all_of(session, m.Company) == []
        assert actions(session, execution)[0].dry_run is True

    def test_6_tool_specs_describe_every_tool(self):
        """Every tool is offered with its level and JSON schema; none touches invoices or payments."""
        specs = {spec["name"]: spec for spec in note_tools.tool_specs()}
        assert specs["update_contact_details"]["level"] == "propuesta"
        assert specs["create_order"]["input_schema"]["type"] == "object"
        assert not any("invoice" in name and "pending" not in name for name in specs)


class TestCustomerTools:
    """Tests for the customer tools: create_company, create_contact, set_customer_status, record_interaction."""

    def test_0_new_company_is_marked_for_review(self, session):
        """A company created by the agent is a customer, 'Contactado' and pending review, without address."""
        _, execution = start_execution(session)
        result = run_tool(session, execution, "create_company", name="Bar La Esquina", city="Ronda",
                          company_types=["restaurante"])
        company = session.get(m.Company, uuid.UUID(result["company_id"]))
        assert (company.pending_review, company.customer_status, company.roles) == (True, "Contactado", ["Cliente"])
        assert actions(session, execution)[0].target_id == company.id

    def test_1_similar_company_is_not_duplicated(self, session):
        """Creating a company whose name is like an existing one is refused."""
        make_company(session, "Restaurante Casa Pepe")
        _, execution = start_execution(session)
        result = run_tool(session, execution, "create_company", name="Restaurante Casa Pepe ")
        assert "Ya existe" in result["error"]
        assert len(all_of(session, m.Company)) == 1

    def test_2_new_contact_is_marked_for_review(self, session):
        """A contact added by the agent is pending review."""
        company = make_company(session)
        _, execution = start_execution(session)
        result = run_tool(session, execution, "create_contact", company_id=company.id, first_name="Juan")
        assert session.get(m.Contact, uuid.UUID(result["contact_id"])).pending_review is True

    def test_3_status_change_is_recorded(self, session):
        """Moving a customer along the funnel keeps the change history."""
        company = make_company(session)
        _, execution = start_execution(session)
        run_tool(session, execution, "set_customer_status", company_id=company.id, status="Muy interesado")
        session.refresh(company)
        assert company.customer_status == "Muy interesado"
        assert company.status_changes[0].new_value == "Muy interesado"

    def test_4_note_is_filled_in_as_an_interaction(self, session):
        """record_interaction links the note and fills type, direction, summary and the incident flag."""
        company = make_company(session)
        contact = make_contact(session, company, "Juan")
        note, execution = start_execution(session, transcript="Ha llamado Juan quejándose de que el shiitake llegó blando")
        run_tool(session, execution, "record_interaction", company_id=company.id, contact_id=contact.id,
                 type="Llamada", direction="Entrante", summary="Queja: el shiitake llegó blando", is_incident=True)
        session.refresh(note)
        assert (note.company_id, note.contact_id, note.type, note.direction) == (company.id, contact.id, "Llamada", "Entrante")
        assert note.is_incident is True

    def test_5_contact_details_wait_for_the_user(self, session):
        """Changing a phone is a proposal; it is applied only when the user confirms it."""
        contact = make_contact(session, make_company(session), "Juan", phone="+34600000000")
        _, execution = start_execution(session)
        result = run_tool(session, execution, "update_contact_details", contact_id=contact.id, phone="+34611111111")
        session.refresh(contact)
        assert contact.phone == "+34600000000"
        proposal = note_tools.apply_proposal(session, uuid.UUID(result["proposal_id"]), "laura@example.com")
        session.refresh(contact)
        assert contact.phone == "+34611111111"
        assert (proposal.status, proposal.resolved_by) == (e.ProposalStatus.APPLIED, "laura@example.com")


class TestOrderTools:
    """Tests for the order tools: create_order, set_order_status, update_order_lines."""

    def test_0_order_is_created_and_linked_to_the_note(self, session):
        """create_order creates an agent order whose source is the note."""
        company, product = make_company(session), make_product(session)
        note, execution = start_execution(session, transcript="Casa Pepe quiere 3 kilos de boletus para el viernes")
        result = run_tool(session, execution, "create_order", company_id=company.id, delivery_date="2026-12-11",
                          lines=[{"product_id": str(product.id), "quantity": "3"}])
        order = session.get(m.Order, uuid.UUID(result["order_id"]))
        assert (order.created_by_agent, order.source_interaction_id) == (True, note.id)

    def test_1_price_must_be_said_in_the_note(self, session):
        """A price is refused unless its words are in the transcript."""
        company, product = make_company(session), make_product(session)
        _, execution = start_execution(session, transcript="3 kilos de boletus a 30 euros el kilo")
        line = {"product_id": str(product.id), "quantity": "3", "agreed_unit_price_after_tax": "32"}
        assert "precio" in run_tool(session, execution, "create_order", company_id=company.id, lines=[line])["error"]
        line["price_said_in_note"] = "a 30 euros el kilo"
        line["agreed_unit_price_after_tax"] = "30"
        assert "order_id" in run_tool(session, execution, "create_order", company_id=company.id, lines=[line])

    def test_2_delivered_order_asks_for_the_invoice(self, session):
        """Setting an order as delivered is automatic and creates the "crear_factura" task."""
        order = make_order(session, make_company(session), make_product(session))
        _, execution = start_execution(session)
        run_tool(session, execution, "set_order_status", order_id=order.id, status="Entregado")
        session.refresh(order)
        assert order.status == "Entregado"
        assert [t.kind for t in all_of(session, m.Task)] == [e.TaskKind.CREATE_INVOICE]

    def test_3_cancelling_is_a_proposal(self, session):
        """Cancelling an order waits for the user; discarding the proposal leaves the order as it was."""
        order = make_order(session, make_company(session), make_product(session))
        _, execution = start_execution(session)
        result = run_tool(session, execution, "set_order_status", order_id=order.id, status="Cancelado")
        note_tools.discard_proposal(session, uuid.UUID(result["proposal_id"]), "laura@example.com")
        session.refresh(order)
        assert order.status == "Nuevo"

    def test_4_lines_of_a_new_order_change_directly(self, session):
        """A new order's lines are changed at once; a confirmed order's change becomes a proposal."""
        product = make_product(session)
        company = make_company(session)
        new, confirmed = make_order(session, company, product), make_order(session, company, product, status="Confirmado")
        _, execution = start_execution(session)
        lines = [{"product_id": str(product.id), "quantity": "7"}]
        assert "order_id" in run_tool(session, execution, "update_order_lines", order_id=new.id, lines=lines)
        assert "proposal_id" in run_tool(session, execution, "update_order_lines", order_id=confirmed.id, lines=lines)
        session.refresh(new)
        session.refresh(confirmed)
        assert [str(i.quantity.normalize()) for i in new.items] == ["7"]
        assert [str(i.quantity.normalize()) for i in confirmed.items] == ["5"]

    def test_5_draft_keeps_what_is_missing(self, session):
        """An unclear order is saved as a draft that lists what is missing."""
        _, execution = start_execution(session)
        result = run_tool(session, execution, "save_order_draft", reason="No sé qué cliente es",
                          lines=[{"product_name": "boletus", "quantity": "2"}])
        assert result["missing"]
        assert len(all_of(session, m.OrderDraft)) == 1


class TestFactAndTaskTools:
    """Tests for the facts, tasks and question tools."""

    def test_0_fact_is_added_and_replaced(self, session):
        """add_fact stores a new-looking fact tied to the note; replace_fact archives the old one."""
        company = make_company(session)
        note, execution = start_execution(session)
        first = run_tool(session, execution, "add_fact", company_id=company.id, topic="reparto", text="Martes")
        second = run_tool(session, execution, "replace_fact", fact_id=first["fact_id"], text="Jueves")
        fact = session.get(m.CompanyFact, uuid.UUID(second["fact_id"]))
        assert (fact.topic, fact.created_by_agent, fact.source_interaction_id, fact.seen_at) == ("Reparto", True, note.id, None)

    def test_1_profile_shows_facts_and_hides_contact_data(self, session):
        """The customer profile lists facts and topics but no phones or emails."""
        company = make_company(session, phone="+34950000000")
        make_contact(session, company, "Juan", phone="+34600000000", email="juan@example.com")
        _, execution = start_execution(session)
        run_tool(session, execution, "add_fact", company_id=company.id, topic="Pago", text="Bizum")
        profile = run_tool(session, execution, "get_customer_profile", company_id=company.id)
        assert [f["text"] for f in profile["facts"]] == ["Bizum"]
        assert "Reparto" in profile["known_topics"]
        assert "+34600000000" not in str(profile) and "juan@example.com" not in str(profile)

    def test_2_follow_up_task_with_date(self, session):
        """A follow-up task is tied to the company and to the note it came from."""
        company = make_company(session)
        note, execution = start_execution(session)
        result = run_tool(session, execution, "create_task", title="Llamar a Juan", company_id=company.id,
                          due_date="2026-12-17")
        task = session.get(m.Task, uuid.UUID(result["task_id"]))
        assert (task.kind, task.due_date, task.interaction_id, task.created_by_agent) == (
            e.TaskKind.FOLLOW_UP, date(2026, 12, 17), note.id, True)

    def test_3_invoice_task_needs_its_order(self, session):
        """A "crear_factura" task without an order is refused."""
        company = make_company(session)
        _, execution = start_execution(session)
        result = run_tool(session, execution, "create_task", title="Facturar", kind="crear_factura", company_id=company.id)
        assert "order_id" in result["error"]

    def test_4_ask_user_stores_the_question_once(self, session):
        """The question is stored in the note; a second one while unanswered is refused."""
        note, execution = start_execution(session)
        run_tool(session, execution, "ask_user", question="¿Pepe de Casa Pepe o del Bar Pepe?", options=["Casa Pepe", "Bar Pepe"])
        session.refresh(note)
        assert note.agent_question["options"] == ["Casa Pepe", "Bar Pepe"]
        assert "error" in run_tool(session, execution, "ask_user", question="¿Otra?")


class TestSummaryTool:
    """Tests for update_summary."""

    def test_0_summary_is_rewritten_and_shown_in_the_profile(self, session):
        """update_summary replaces the whole summary, leaves the description alone and shows in the profile."""
        company = make_company(session, description="Lo escribe Laura")
        _, execution = start_execution(session)
        run_tool(session, execution, "update_summary", company_id=company.id, summary="Cliente nuevo.")
        run_tool(session, execution, "update_summary", company_id=company.id, summary="Cliente   fijo,\n compra boletus.")
        session.refresh(company)
        assert company.agent_summary == "Cliente fijo, compra boletus."
        assert company.agent_summary_at is not None
        assert company.description == "Lo escribe Laura"
        profile = run_tool(session, execution, "get_customer_profile", company_id=company.id)
        assert profile["summary"] == "Cliente fijo, compra boletus."

    def test_1_too_long_summary_is_refused(self, session, monkeypatch):
        """A summary over note_agent.summary_max_chars is an error and changes nothing."""
        monkeypatch.setitem(settings.note_agent.as_dict(), "summary_max_chars", 10)
        company = make_company(session)
        _, execution = start_execution(session)
        result = run_tool(session, execution, "update_summary", company_id=company.id, summary="Demasiado largo para caber")
        assert "demasiado largo" in result["error"]
        session.refresh(company)
        assert company.agent_summary is None
