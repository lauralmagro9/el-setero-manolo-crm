"""Tests for the order agent (the language model is always scripted: it only returns the extracted data)."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import errors
from el_setero_manolo_app.crm.services.agents import order_agent

from tests.utils.factories import make_company, make_contact, make_interaction, make_product, make_voice_note
from tests.utils.llm import extraction


@pytest.fixture
def mushroom_shop(session):
    """Return (company, contact, product): Alberto García of Restaurante X, who buys rebozuelos (a.k.a. chantarelas)."""
    company = make_company(session, "Restaurante X")
    contact = make_contact(session, company, "Alberto", last_name="García")
    product = make_product(session, "Rebozuelos frescos", species="Cantharellus", aliases=["chantarelas"])
    make_product(session, "Boletus edulis fresco")
    return company, contact, product


def orders(session) -> list[m.Order]:
    """Return every order in the database."""
    return list(session.scalars(select(m.Order)).unique())


def alert_types(session) -> list[str]:
    """Return the type of every alert."""
    return [a.type for a in session.scalars(select(m.Alert))]


class TestProcessInteraction:
    """Tests for order_agent.process_interaction."""

    def test_0_voice_note_becomes_an_order(self, session, scripted_llm, mushroom_shop):
        """Alberto asks for 5 kg of chantarelas: one order with one 5 kg line made by the agent."""
        company, contact, product = mushroom_shop
        note = make_voice_note(session)
        llm = scripted_llm(extraction(contact="Alberto", items=[("chantarelas", 5)], date="2026-11-20"))
        execution = order_agent.process_interaction(session, note.id, llm)

        [order] = orders(session)
        assert order.created_by_agent is True
        assert order.source_interaction_id == note.id
        assert order.company_id == company.id and order.contact_id == contact.id
        assert order.status == "Nuevo"
        assert str(order.requested_delivery_date) == "2026-11-20"
        [item] = order.items
        assert item.product_id == product.id and item.quantity == Decimal("5") and item.unit == "kg"
        session.refresh(note)
        assert note.processing_status == "procesada"
        assert note.company_id == company.id and note.contact_id == contact.id  # linked by the agent
        assert execution.status == "correcta"
        assert execution.model == "scripted-model"
        assert [c["tool"] for c in execution.tool_calls] == ["extract", "find_contact", "find_product", "create_order"]
        assert execution.tool_calls[2]["result"]["candidates"][0]["name"] == "Rebozuelos frescos"  # alias matched
        assert execution.output["order_id"] == str(order.id)
        assert execution.output["usage"] == {"prompt_tokens": 10, "completion_tokens": 5}
        [alert] = session.scalars(select(m.Alert)).all()  # the date was given: only the "processed" notice
        assert alert.type == "nota_procesada"

    def test_1_ambiguous_customer_leaves_a_draft_and_creates_no_order(self, session, scripted_llm, mushroom_shop):
        """Two Albertos: the search reports the ambiguity, a draft lists the candidates and no order exists."""
        make_contact(session, make_company(session, "Bar Y"), "Alberto", last_name="Pérez")
        note = make_voice_note(session)
        llm = scripted_llm(extraction(contact="Alberto", items=[("chantarelas", 5)]))
        execution = order_agent.process_interaction(session, note.id, llm)

        assert execution.tool_calls[1]["result"]["ambiguous"] is True
        assert orders(session) == []
        draft = session.scalars(select(m.OrderDraft)).unique().one()
        assert draft.company_id is None and "podría ser" in draft.reason and "Pérez" in draft.reason
        assert alert_types(session) == ["pedido_incompleto"]
        assert execution.status == "requiere_revisión"
        session.refresh(note)
        assert note.processing_status == "procesada"

    def test_2_unclear_note_is_flagged_for_review(self, session, scripted_llm, mushroom_shop):
        """A note the model cannot understand raises a review alert: no order and no draft."""
        note = make_voice_note(session, transcript="mmm eso del otro día")
        execution = order_agent.process_interaction(
            session, note.id, scripted_llm(extraction("unclear", summary="Nota ininteligible")))
        assert orders(session) == [] and session.scalars(select(m.OrderDraft)).unique().all() == []
        [alert] = session.scalars(select(m.Alert)).all()
        assert alert.type == "nota_en_revision" and alert.interaction_id == note.id
        assert "Nota ininteligible" in alert.message
        assert execution.status == "requiere_revisión" and execution.output["flag_reason"] == alert.message

    def test_3_create_order_is_refused_after_flagging(self, session, mushroom_shop):
        """Once flagged for review the agent cannot create an order anyway."""
        company, _, product = mushroom_shop
        toolbox = order_agent.OrderToolbox(session, make_voice_note(session))
        toolbox.run("flag_for_review", {"reason": "Cantidad dudosa"})
        result = toolbox.run("create_order", {
            "company_id": str(company.id), "items": [{"product_id": str(product.id), "quantity": 5}]})
        assert "error" in result
        assert orders(session) == []

    def test_4_invalid_quantity_or_product_creates_nothing(self, session, mushroom_shop):
        """A zero quantity, an unknown product and a malformed id are rejected without writing anything."""
        company, _, product = mushroom_shop
        toolbox = order_agent.OrderToolbox(session, make_voice_note(session))
        unknown = "00000000-0000-0000-0000-000000000001"
        results = [
            toolbox.run("create_order", {"company_id": str(company.id),
                                         "items": [{"product_id": str(product.id), "quantity": 0}]}),
            toolbox.run("create_order", {"company_id": str(company.id),
                                         "items": [{"product_id": unknown, "quantity": 2}]}),
            toolbox.run("create_order", {"company_id": str(company.id),
                                         "items": [{"product_id": "not-a-uuid", "quantity": 2}]}),
        ]
        assert all("error" in result for result in results)
        assert orders(session) == []

    def test_5_contact_of_another_company_is_rejected(self, session, mushroom_shop):
        """The contact must belong to the company of the order."""
        _, contact, product = mushroom_shop
        other = make_company(session, "Bar Y")
        toolbox = order_agent.OrderToolbox(session, make_voice_note(session))
        result = toolbox.run("create_order", {
            "company_id": str(other.id), "contact_id": str(contact.id),
            "items": [{"product_id": str(product.id), "quantity": 2}]})
        assert "no pertenece" in result["error"]
        assert orders(session) == []

    def test_6_model_failure_leaves_the_note_in_error(self, session, scripted_llm, mushroom_shop):
        """If the model fails the note becomes error (so it can be retried) and the run is logged."""
        note = make_voice_note(session)
        execution = order_agent.process_interaction(session, note.id, scripted_llm(RuntimeError("Groq caído")))
        session.refresh(note)
        assert note.processing_status == "error"
        assert execution.status == "error" and "Groq caído" in execution.output["error"]
        assert execution.finished_at is not None

    def test_7_note_already_claimed_is_skipped(self, session, scripted_llm, mushroom_shop):
        """A note that is not pending (another worker has it) is left alone and the model is not called."""
        note = make_voice_note(session, processing_status="procesando")
        llm = scripted_llm()
        assert order_agent.process_interaction(session, note.id, llm) is None
        assert llm.calls == []

    def test_8_missing_key_raises_without_claiming(self, session, monkeypatch, mushroom_shop):
        """Without a Groq key the note stays pending."""
        monkeypatch.setitem(order_agent.settings.agents.as_dict(), "api_key", "")
        note = make_voice_note(session)
        with pytest.raises(errors.ConfigurationError):
            order_agent.process_interaction(session, note.id)
        session.refresh(note)
        assert note.processing_status == "pendiente"

    def test_9_note_without_order_is_only_linked(self, session, scripted_llm, mushroom_shop):
        """A note that is not an order can just be assigned to the customer."""
        company, contact, _ = mushroom_shop
        note = make_voice_note(session, transcript="He hablado con Alberto, quiere que le llame el lunes")
        execution = order_agent.process_interaction(session, note.id, scripted_llm(extraction("not_order", contact="Alberto")))
        assert orders(session) == []
        session.refresh(note)
        assert note.company_id == company.id and note.contact_id == contact.id
        assert note.processing_status == "procesada" and execution.status == "correcta"
        assert [c["tool"] for c in execution.tool_calls][-1] == "link_interaction"

    def test_10_order_without_delivery_date_is_kept_and_the_user_is_asked(self, session, scripted_llm, mushroom_shop):
        """No date in the note: the order is created anyway and an alert asks the user to fill it in."""
        company, _, _ = mushroom_shop
        note = make_voice_note(session)
        execution = order_agent.process_interaction(
            session, note.id, scripted_llm(extraction(company="Restaurante X", items=[("boletus", 5)])))

        [order] = orders(session)
        assert order.requested_delivery_date is None
        alert = session.scalars(select(m.Alert).where(m.Alert.type == "pedido_sin_fecha_entrega")).one()
        assert alert.severity == "aviso"
        assert alert.order_id == order.id and alert.company_id == company.id and alert.interaction_id == note.id
        assert "Restaurante X" in alert.message
        assert execution.status == "correcta"  # not ambiguity: no review needed
        session.refresh(note)
        assert note.processing_status == "procesada"

    def test_11_processed_note_raises_an_alert_with_the_links(self, session, scripted_llm, mushroom_shop):
        """The user is notified of how the note was linked: company, contact and the order created."""
        company, contact, _ = mushroom_shop
        note = make_voice_note(session)
        llm = scripted_llm(extraction(
            contact="Alberto", company="Restaurante X", items=[("chantarelas", 5)], date="2026-11-20"))
        order_agent.process_interaction(session, note.id, llm)

        [order] = orders(session)
        alert = session.scalars(select(m.Alert).where(m.Alert.type == "nota_procesada")).one()
        assert alert.severity == "info" and alert.read_at is None
        assert alert.interaction_id == note.id and alert.company_id == company.id and alert.order_id == order.id
        assert alert.data == {
            "company_name": "Restaurante X", "contact_id": str(contact.id), "contact_name": "Alberto García",
        }
        assert "Restaurante X (Alberto García)" in alert.message
        assert "5 kg de Rebozuelos frescos" in alert.message and "20/11/2026" in alert.message

    def test_12_processed_note_without_customer_is_still_notified(self, session, scripted_llm, mushroom_shop):
        """A note that could not be linked to anyone still raises the notice, so the user can assign it."""
        note = make_voice_note(session, transcript="Recuerda llamar al proveedor")
        order_agent.process_interaction(session, note.id, scripted_llm(extraction("not_order")))
        alert = session.scalars(select(m.Alert).where(m.Alert.type == "nota_procesada")).one()
        assert alert.company_id is None and alert.order_id is None
        assert "sin empresa vinculada" in alert.message

    def test_13_flagged_or_failed_note_gets_no_processed_notice(self, session, scripted_llm, mushroom_shop):
        """A flagged note has its own review alert and a failed one is retried: neither says processed."""
        flagged = make_voice_note(session)
        order_agent.process_interaction(session, flagged.id, scripted_llm(extraction("unclear")))
        failed = make_voice_note(session, transcript="Otra")
        order_agent.process_interaction(session, failed.id, scripted_llm(RuntimeError("caído")))
        assert alert_types(session) == ["nota_en_revision"]


class TestResolution:
    """How the agent turns the names of a note into a customer and products (or into a draft)."""

    def run(self, session, scripted_llm, extracted, **note_fields):
        """Process a new voice note whose extraction is `extracted`; return its execution."""
        note = make_voice_note(session, **note_fields)
        return order_agent.process_interaction(session, note.id, scripted_llm(extracted))

    def test_0_person_and_company_pick_the_right_alberto(self, session, scripted_llm, mushroom_shop):
        """Two Albertos in different companies: naming the business tells them apart."""
        other = make_company(session, "Bar Y")
        perez = make_contact(session, other, "Alberto", last_name="Pérez")
        self.run(session, scripted_llm, extraction(
            contact="Alberto", company="Bar Y", items=[("chantarelas", 2)], date="2026-11-20"))
        [order] = orders(session)
        assert order.company_id == other.id and order.contact_id == perez.id

    def test_1_unknown_company_leaves_a_draft(self, session, scripted_llm, mushroom_shop):
        """A business that is not in the CRM is never replaced by a similar person: the user decides."""
        execution = self.run(session, scripted_llm, extraction(
            contact="Alberto", company="Mesón del Puerto", items=[("chantarelas", 2)]))
        draft = session.scalars(select(m.OrderDraft)).unique().one()
        assert orders(session) == [] and draft.company_id is None
        assert "no encuentro la empresa «Mesón del Puerto»" in draft.reason
        assert execution.status == "requiere_revisión"

    def test_2_unknown_person_of_a_known_company_still_gets_the_order(self, session, scripted_llm, mushroom_shop):
        """The company is certain: the order is created without a contact."""
        company, _, _ = mushroom_shop
        self.run(session, scripted_llm, extraction(
            contact="Julián", company="Restaurante X", items=[("boletus", 3)], date="2026-11-20"))
        [order] = orders(session)
        assert order.company_id == company.id and order.contact_id is None

    def test_3_unknown_product_leaves_a_draft_with_the_rest(self, session, scripted_llm, mushroom_shop):
        """The known customer and quantity are kept; the product the user must choose is named in the reason."""
        company, contact, _ = mushroom_shop
        self.run(session, scripted_llm, extraction(contact="Alberto", items=[("trufa negra", 5)]))
        draft = session.scalars(select(m.OrderDraft)).unique().one()
        assert orders(session) == []
        assert draft.company_id == company.id and draft.contact_id == contact.id
        assert draft.items == [{"product_id": None, "product_name": "trufa negra", "quantity": "5", "unit": None}]
        assert "no encuentro el producto «trufa negra»" in draft.reason

    def test_4_missing_quantity_leaves_a_draft_with_the_product(self, session, scripted_llm, mushroom_shop):
        """The product is found but no amount was said: it is never guessed."""
        _, _, product = mushroom_shop
        self.run(session, scripted_llm, extraction(contact="Alberto", items=[("rebozuelos", None)]))
        draft = session.scalars(select(m.OrderDraft)).unique().one()
        assert draft.items[0]["product_id"] == str(product.id) and draft.items[0]["quantity"] is None
        assert "falta la cantidad de «rebozuelos»" in draft.reason

    def test_5_company_already_assigned_to_the_note_is_used(self, session, scripted_llm, mushroom_shop):
        """The user had assigned the note to a customer and the note names nobody: that customer is kept."""
        company, _, _ = mushroom_shop
        self.run(session, scripted_llm, extraction(items=[("boletus", 3)], date="2026-11-20"), company_id=company.id)
        [order] = orders(session)
        assert order.company_id == company.id

    def test_6_note_assigned_to_another_company_is_not_guessed(self, session, scripted_llm, mushroom_shop):
        """The note is assigned to Bar Y but speaks of Alberto (Restaurante X): contradiction, so a draft."""
        other = make_company(session, "Bar Y")
        self.run(session, scripted_llm, extraction(contact="Alberto", items=[("boletus", 3)]), company_id=other.id)
        draft = session.scalars(select(m.OrderDraft)).unique().one()
        assert orders(session) == [] and "asignada a Bar Y" in draft.reason

    def test_7_invalid_delivery_date_is_ignored(self, session, scripted_llm, mushroom_shop):
        """A date the model wrote badly is dropped (never guessed): the order has none and the user is asked."""
        self.run(session, scripted_llm, extraction(contact="Alberto", items=[("boletus", 3)], date="mañana"))
        [order] = orders(session)
        assert order.requested_delivery_date is None
        assert "pedido_sin_fecha_entrega" in alert_types(session)


class TestReleaseStale:
    """Tests for order_agent.release_stale (notes whose process died while 'procesando')."""

    @staticmethod
    def stuck_note(session, minutes: int, **overrides):
        """Return a voice note left 'procesando' `minutes` ago, with its unfinished execution."""
        when = datetime.now() - timedelta(minutes=minutes)
        note = make_voice_note(session, processing_status="procesando", modified_at=when, **overrides)
        session.add(m.AgentExecution(agent_name="order_agent", started_at=when, interaction_id=note.id,
                                     status="error", tool_calls=[]))
        session.commit()
        return note

    def test_0_old_note_goes_back_to_pending_and_its_execution_is_closed(self, session, mushroom_shop):
        """A note stuck for longer than the timeout is pending again and the open execution gets an end."""
        note = self.stuck_note(session, minutes=60)
        assert order_agent.release_stale(session) == 1
        session.refresh(note)
        assert note.processing_status == "pendiente"
        execution = session.scalars(select(m.AgentExecution)).one()
        assert execution.finished_at is not None and "interrumpida" in execution.output["error"]

    def test_1_old_note_with_an_order_is_closed_not_retried(self, session, mushroom_shop):
        """If the dead run already created the order, the note is 'procesada' so it is not duplicated."""
        company, _, product = mushroom_shop
        note = self.stuck_note(session, minutes=60)
        order_agent.OrderToolbox(session, note).run(
            "create_order", {"company_id": str(company.id), "items": [{"product_id": str(product.id), "quantity": 2}]})
        note.processing_status = "procesando"
        note.modified_at = datetime.now() - timedelta(minutes=60)
        session.commit()
        assert order_agent.release_stale(session) == 1
        session.refresh(note)
        assert note.processing_status == "procesada" and len(orders(session)) == 1

    def test_2_recent_note_is_left_alone(self, session, mushroom_shop):
        """A note claimed a minute ago may still be running: it is not touched."""
        note = self.stuck_note(session, minutes=1)
        assert order_agent.release_stale(session) == 0
        session.refresh(note)
        assert note.processing_status == "procesando"

    def test_3_process_pending_retries_the_stuck_note(self, session, scripted_llm, mushroom_shop):
        """process_pending frees the stuck note first and then processes it like any pending one."""
        self.stuck_note(session, minutes=60)
        result = order_agent.process_pending(session, scripted_llm(extraction("not_order")))
        assert result.processed == 1


class TestProcessPending:
    """Tests for order_agent.process_pending."""

    def test_0_processes_only_pending_voice_notes(self, session, scripted_llm, mushroom_shop):
        """Two pending voice notes are processed; a manual note is ignored. The summary counts each outcome."""
        company, _, _ = mushroom_shop
        make_voice_note(session)
        make_voice_note(session, transcript="Otra nota")
        make_interaction(session, company, processing_status="pendiente")  # manual: not for the agent
        llm = scripted_llm(
            extraction(company="Restaurante X", items=[("boletus", 3)], date="2026-11-20"),
            extraction("unclear"),
        )
        result = order_agent.process_pending(session, llm)
        assert result.model_dump() == {"processed": 2, "orders_created": 1, "needs_review": 1, "errors": 0}
        assert len(orders(session)) == 1

    def test_1_respects_the_limit(self, session, scripted_llm, mushroom_shop):
        """Only `limit` notes are processed per call."""
        make_voice_note(session)
        make_voice_note(session)
        result = order_agent.process_pending(session, scripted_llm(extraction("not_order")), limit=1)
        assert result.processed == 1


def private_note(session, **overrides):
    """Insert a private contact and a voice note the user linked to them."""
    contact = m.Contact(first_name="Carla")
    session.add(contact)
    session.commit()
    return contact, make_voice_note(session, contact_id=contact.id, **overrides)


class TestPrivateCustomer:
    """Tests for voice notes the user linked to a contact without company."""

    def test_0_order_for_the_chosen_contact(self, session, scripted_llm, mushroom_shop):
        """The order is private, even when the name in the note matches a company contact."""
        contact, note = private_note(session)
        order_agent.process_interaction(
            session, note.id, scripted_llm(extraction(contact="Alberto", items=[("chantarelas", 5)])))
        [order] = orders(session)
        assert order.company_id is None and order.contact_id == contact.id
        session.refresh(note)
        assert note.company_id is None and note.contact_id == contact.id

    def test_1_note_that_is_not_an_order_keeps_the_contact(self, session, scripted_llm, mushroom_shop):
        """The agent does not move the note to another customer."""
        contact, note = private_note(session)
        order_agent.process_interaction(
            session, note.id, scripted_llm(extraction("not_order", contact="Alberto")))
        session.refresh(note)
        assert note.company_id is None and note.contact_id == contact.id

    def test_2_incomplete_order_can_be_completed(self, client, session, scripted_llm, mushroom_shop):
        """The draft of a private customer only misses its data, not a company."""
        contact, note = private_note(session)
        order_agent.process_interaction(
            session, note.id, scripted_llm(extraction(items=[("chantarelas", None)])))
        draft = session.scalars(select(m.OrderDraft)).unique().one()
        assert draft.company_id is None and draft.contact_id == contact.id
        product = mushroom_shop[2]
        response = client.post(f"/api/order-drafts/{draft.id}/complete", json={
            "items": [{"product_id": str(product.id), "quantity": "2"}]})
        assert response.status_code in (200, 201), response.text
        [order] = orders(session)
        assert order.company_id is None and order.contact_id == contact.id


class TestSameNameProducts:
    """Tests for products that share their name and differ in species."""

    def test_0_species_decides_and_the_name_alone_is_doubtful(self, session, scripted_llm):
        """"trufa" leaves a draft naming both; "trufa melanosporum" makes the order of that one."""
        make_contact(session, make_company(session, "Restaurante X"), "Alberto")
        black = make_product(session, "Trufa", species="Tuber melanosporum")
        make_product(session, "Trufa", species="Tuber aestivum")
        doubtful = make_voice_note(session)
        order_agent.process_interaction(session, doubtful.id, scripted_llm(extraction(contact="Alberto", items=[("trufa", 1)])))
        assert orders(session) == []
        [draft] = session.scalars(select(m.OrderDraft)).unique().all()
        assert "Trufa · Tuber melanosporum" in draft.reason and "Trufa · Tuber aestivum" in draft.reason
        clear = make_voice_note(session)
        order_agent.process_interaction(
            session, clear.id, scripted_llm(extraction(contact="Alberto", items=[("trufa melanosporum", 1)])))
        [order] = orders(session)
        assert order.items[0].product_id == black.id
