"""Tests for the tasks service, including the tasks the CRM creates and closes by itself."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from el_setero_manolo_app import enums as e
from el_setero_manolo_app import models as m
from el_setero_manolo_app import schemas as s
from el_setero_manolo_app.crm.services import orders as orders_svc
from el_setero_manolo_app.crm.services import payments as payments_svc
from el_setero_manolo_app.crm.services import tasks as tasks_svc
from el_setero_manolo_app.crm.services.errors import ConflictError, InvalidReferenceError

from tests.utils.factories import make_company, make_order, make_product
from tests.utils.invoice_api import issue_invoice


def tasks_of(session, kind) -> list[m.Task]:
    """Return every task of `kind`."""
    return list(session.scalars(select(m.Task).where(m.Task.kind == kind)).unique())


class TestCreateTask:
    """Tests for tasks.create_task, complete_task and dismiss_task."""

    def test_0_task_needs_a_subject(self, session):
        """A task not tied to a customer, order or invoice is refused."""
        with pytest.raises(InvalidReferenceError):
            tasks_svc.create_task(session, title="Llamar")

    def test_1_company_is_taken_from_the_order(self, session):
        """A task about an order belongs to the order's company."""
        company = make_company(session)
        order = make_order(session, company, make_product(session))
        task = tasks_svc.create_task(session, title="Revisar", order_id=order.id)
        assert task.company_id == company.id
        assert task.status == e.TaskStatus.PENDING

    def test_2_same_dedupe_key_twice_is_a_conflict(self, session):
        """A second task with the same dedupe key is refused."""
        company = make_company(session)
        tasks_svc.create_task(session, title="A", company_id=company.id, dedupe="k")
        with pytest.raises(ConflictError):
            tasks_svc.create_task(session, title="B", company_id=company.id, dedupe="k")

    def test_3_complete_and_dismiss(self, session):
        """Completing closes as done by hand; dismissing closes as ignored; a closed task cannot be closed again."""
        company = make_company(session)
        done = tasks_svc.complete_task(session, tasks_svc.create_task(session, title="A", company_id=company.id).id)
        ignored = tasks_svc.dismiss_task(session, tasks_svc.create_task(session, title="B", company_id=company.id).id)
        assert (done.status, done.closed_reason) == (e.TaskStatus.DONE, e.TaskCloseReason.MANUAL)
        assert (ignored.status, ignored.closed_reason) == (e.TaskStatus.DISMISSED, e.TaskCloseReason.IGNORED)
        with pytest.raises(ConflictError):
            tasks_svc.complete_task(session, done.id)

    def test_4_list_puts_dated_tasks_first(self, session):
        """Pending tasks are listed by due date, undated ones last; closed ones are hidden."""
        company = make_company(session)
        tasks_svc.create_task(session, title="Sin fecha", company_id=company.id)
        tasks_svc.create_task(session, title="Tarde", company_id=company.id, due_date=date(2026, 12, 20))
        tasks_svc.create_task(session, title="Pronto", company_id=company.id, due_date=date(2026, 12, 10))
        closed = tasks_svc.create_task(session, title="Hecha", company_id=company.id)
        tasks_svc.complete_task(session, closed.id)
        items, total = tasks_svc.list_tasks(session)
        assert [t.title for t in items] == ["Pronto", "Tarde", "Sin fecha"]
        assert total == 3

    def test_5_due_until_hides_later_tasks(self, session):
        """With due_until, tasks due later are hidden; overdue, same-day and undated ones are kept."""
        company = make_company(session)
        tasks_svc.create_task(session, title="Sin fecha", company_id=company.id)
        tasks_svc.create_task(session, title="Vencida", company_id=company.id, due_date=date(2026, 12, 1))
        tasks_svc.create_task(session, title="Domingo", company_id=company.id, due_date=date(2026, 12, 27))
        tasks_svc.create_task(session, title="Siguiente", company_id=company.id, due_date=date(2026, 12, 28))
        items, total = tasks_svc.list_tasks(session, due_until=date(2026, 12, 27))
        assert [t.title for t in items] == ["Vencida", "Domingo", "Sin fecha"]
        assert total == 3


class TestUpdateTask:
    """Tests for PATCH /api/tasks/{id}."""

    def test_0_edits_only_the_fields_sent(self, client, session):
        """Title, description and date change; what is not sent stays, and the date can be removed."""
        company = make_company(session)
        task = client.post("/api/tasks", json={"title": "Llamar", "company_id": str(company.id), "due_date": "2026-12-24"}).json()
        url = f"/api/tasks/{task['id']}"
        body = client.patch(url, json={"title": " Llamar a Ana ", "description": "Por la tarde"}).json()
        assert (body["title"], body["description"], body["due_date"]) == ("Llamar a Ana", "Por la tarde", "2026-12-24")
        body = client.patch(url, json={"due_date": None}).json()
        assert (body["title"], body["due_date"], body["company_id"]) == ("Llamar a Ana", None, str(company.id))

    def test_1_invalid_edits(self, client, session):
        """A task keeps a title, and an unknown one returns 404."""
        task = client.post("/api/tasks", json={"title": "Llamar", "company_id": str(make_company(session).id)}).json()
        for title in ("  ", None):
            assert client.patch(f"/api/tasks/{task['id']}", json={"title": title}).status_code == 422
        assert client.patch(f"/api/tasks/{uuid.uuid4()}", json={"title": "x"}).status_code == 404


class TestInvoiceTask:
    """Tests for the "crear_factura" task created when an order is delivered and closed when it is invoiced."""

    def test_0_delivered_order_gets_one_task(self, session):
        """Marking an order as delivered creates one task; marking it again does not repeat it."""
        company = make_company(session, "Casa Pepe")
        order = make_order(session, company, make_product(session))
        orders_svc.update_order(session, order.id, s.OrderUpdate(status=e.OrderStatus.DELIVERED))
        orders_svc.update_order(session, order.id, s.OrderUpdate(status=e.OrderStatus.CONFIRMED))
        orders_svc.update_order(session, order.id, s.OrderUpdate(status=e.OrderStatus.DELIVERED))
        [task] = tasks_of(session, e.TaskKind.CREATE_INVOICE)
        assert task.order_id == order.id
        assert task.company_id == company.id
        assert "Casa Pepe" in task.title

    def test_1_other_statuses_create_nothing(self, session):
        """Confirming an order does not ask for an invoice."""
        order = make_order(session, make_company(session), make_product(session))
        orders_svc.update_order(session, order.id, s.OrderUpdate(status=e.OrderStatus.CONFIRMED))
        assert tasks_of(session, e.TaskKind.CREATE_INVOICE) == []

    def test_2_issuing_the_invoice_closes_the_task(self, client, session, issuer):
        """An invoice issued for the order closes its task automatically."""
        product = make_product(session)
        order = make_order(session, make_company(session), product)
        orders_svc.update_order(session, order.id, s.OrderUpdate(status=e.OrderStatus.DELIVERED))
        issue_invoice(client, product, order_id=str(order.id))
        session.expire_all()
        [task] = tasks_of(session, e.TaskKind.CREATE_INVOICE)
        assert (task.status, task.closed_reason) == (e.TaskStatus.DONE, e.TaskCloseReason.AUTOMATIC)

    def test_3_already_invoiced_order_gets_no_task(self, client, session, issuer):
        """An order invoiced before being marked delivered does not ask for another invoice."""
        product = make_product(session)
        order = make_order(session, make_company(session), product)
        issue_invoice(client, product, order_id=str(order.id))
        session.expire_all()
        orders_svc.update_order(session, order.id, s.OrderUpdate(status=e.OrderStatus.DELIVERED))
        assert tasks_of(session, e.TaskKind.CREATE_INVOICE) == []


class TestPaymentTask:
    """Tests for the "registrar_cobro" task, closed when its invoice is fully paid."""

    def test_0_full_payment_closes_the_task(self, client, session, issuer):
        """A partial payment leaves the task open; paying the rest closes it."""
        product = make_product(session)
        order = make_order(session, make_company(session), product)
        invoice_id = uuid.UUID(issue_invoice(client, product, order_id=str(order.id))["id"])
        session.expire_all()
        task = tasks_svc.create_task(
            session, kind=e.TaskKind.RECORD_PAYMENT, title="Cobrar", invoice_id=invoice_id,
            dedupe=tasks_svc.dedupe_key(e.TaskKind.RECORD_PAYMENT, "invoice", invoice_id),
        )
        outstanding = payments_svc.get_balance(session, invoice_id).outstanding_amount
        payments_svc.add_payment(session, invoice_id, s.PaymentIn(amount=Decimal("1"), method="bizum"))
        session.refresh(task)
        assert task.status == e.TaskStatus.PENDING
        payments_svc.add_payment(session, invoice_id, s.PaymentIn(amount=outstanding - 1, method="bizum"))
        session.refresh(task)
        assert (task.status, task.closed_reason) == (e.TaskStatus.DONE, e.TaskCloseReason.AUTOMATIC)
