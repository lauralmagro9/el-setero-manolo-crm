"""Tests for creating orders by hand."""

from datetime import datetime

from sqlalchemy import select

from el_setero_manolo_app import enums as e
from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import alerts as alerts_svc

from tests.utils.factories import make_company, make_contact, make_order, make_product
from tests.utils.invoice_api import BILLING, deliver, issue_invoice, order_line, void


class TestCreateOrder:
    """Tests for POST /api/orders."""

    def test_0_company_order_with_price(self, client, session):
        """A company order is created with its lines, agreed price and notes."""
        company, product = make_company(session), make_product(session)
        response = client.post("/api/orders", json={
            "company_id": str(company.id), "notes": "Urgente",
            "items": [{"product_id": str(product.id), "quantity": "3", "agreed_unit_price_after_tax": "18"}]})
        assert response.status_code == 201, response.text
        body = response.json()
        assert (body["company"]["name"], body["status"], body["notes"]) == (company.name, "Nuevo", "Urgente")
        assert float(body["items"][0]["agreed_unit_price_after_tax"]) == 18

    def test_1_private_customer_order(self, client, session):
        """An order without company is accepted, with no price."""
        product = make_product(session)
        response = client.post("/api/orders", json={"items": [{"product_id": str(product.id), "quantity": "1"}]})
        assert response.status_code == 201, response.text
        assert response.json()["company_id"] is None
        assert response.json()["items"][0]["agreed_unit_price_after_tax"] is None

    def test_2_lines_are_mandatory(self, client):
        """An order without lines is refused."""
        assert client.post("/api/orders", json={"items": []}).status_code == 422


class TestLastPrices:
    """Tests for GET /api/orders/last-prices."""

    def test_0_latest_agreed_price_of_the_customer(self, client, session):
        """The newest agreed price of each product; cancelled, unpriced and other customers' orders do not count."""
        company, other = make_company(session, "Bar Sol"), make_company(session, "Bar Luna")
        contact, product = make_contact(session, company), make_product(session)

        def order(customer, price, day, **fields):
            taken = make_order(session, customer, product, **fields)
            taken.requested_at = datetime(2026, 11, day)
            taken.items[0].agreed_unit_price_after_tax = price
            session.commit()
            return taken

        order(company, 18, 1)
        last = order(company, 20, 2)
        order(company, 25, 3, status="Cancelado")
        order(company, None, 4)
        order(other, 30, 5)
        prices = lambda **p: [float(x["agreed_unit_price_after_tax"]) for x in client.get("/api/orders/last-prices", params=p).json()]
        assert prices(company_id=str(company.id)) == [20]
        assert prices(company_id=str(company.id), exclude_order_id=str(last.id)) == [18]
        assert prices(contact_id=str(contact.id)) == prices() == []
        last.company_id, last.contact_id = None, contact.id
        session.commit()
        assert prices(company_id=str(company.id)) == prices(contact_id=str(contact.id)) == [20]


class TestDeleteOrder:
    """Tests for DELETE /api/orders/{id}."""

    def test_0_hides_the_order_with_its_tasks_and_alerts(self, client, session):
        """The order, its lines, tasks and alerts disappear; the rows stay in the database."""
        order = make_order(session, make_company(session), make_product(session))
        order_id = order.id
        session.add(m.Task(title="Preparar", order_id=order_id))
        alerts_svc.create_alert(session, type=e.AlertType.NOTE_PROCESSED, severity=e.AlertSeverity.INFO,
                                message="Pedido creado", order_id=order_id, dedupe_key="x")
        session.commit()
        assert client.delete(f"/api/orders/{order_id}").status_code == 204
        assert client.get(f"/api/orders/{order_id}").status_code == 404
        assert client.get("/api/orders").json()["total"] == 0
        session.expire_all()
        for model in (m.OrderItem, m.Task, m.Alert):
            query = select(model).where(model.order_id == order_id)
            assert session.scalars(query).unique().all() == []
            rows = session.scalars(query.execution_options(include_deleted=True)).unique().all()
            assert [row.deleted_at is not None for row in rows] == [True]

    def test_1_unknown_order(self, client):
        """An order that does not exist gives 404."""
        assert client.delete("/api/orders/00000000-0000-0000-0000-000000000000").status_code == 404

    def test_2_refused_while_invoiced(self, client, session, issuer):
        """An invoice in force blocks the deletion; once voided the order can be deleted and the invoice stays."""
        invoice = issue_invoice(client, make_product(session))
        url = f"/api/orders/{invoice['order_id']}"
        response = client.delete(url)
        assert response.status_code == 409
        assert invoice["invoice_number"] in response.json()["detail"]
        assert client.get(url).status_code == 200
        void(client, invoice)
        assert client.delete(url).status_code == 204
        assert client.get(f"/api/invoices/{invoice['id']}").json()["order_id"] is None

    def test_3_refused_with_a_delivery_note(self, client, session, issuer):
        """A delivery note blocks the deletion until it is deleted."""
        company, product = make_company(session, **BILLING), make_product(session)
        order = make_order(session, company, product)
        note = deliver(client, company, product, order_id=str(order.id), lines=[order_line(order, product)])
        assert client.delete(f"/api/orders/{order.id}").status_code == 409
        assert client.delete(f"/api/delivery-notes/{note['id']}").status_code == 204
        assert client.delete(f"/api/orders/{order.id}").status_code == 204
