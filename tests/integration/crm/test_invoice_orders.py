"""Tests for the orders, contacts and payment state of invoices."""

from sqlalchemy import select

from el_setero_manolo_app import models as m

from tests.utils.factories import make_company, make_contact, make_product
from tests.utils.invoice_api import BILLING, convert, issue_company_document, issue_invoice, kg_line, rectify


class TestInvoiceOrder:
    """Tests for the order created with an invoice."""

    def test_0_company_invoice_creates_a_pending_order(self, client, session, issuer):
        """The company gets an order with the same lines, whose invoice is pending payment."""
        product = make_product(session)
        company = make_company(session, **BILLING)
        invoice = issue_company_document(client, session, product, company)
        orders = client.get("/api/orders", params={"company_id": str(company.id)}).json()["items"]
        assert [o["id"] for o in orders] == [invoice["order_id"]]
        assert orders[0]["status"] == "Entregado"
        assert float(orders[0]["items"][0]["quantity"]) == 10
        assert orders[0]["invoices"] == [
            {"id": invoice["id"], "invoice_number": invoice["invoice_number"], "paid": False}
        ]
        assert invoice["paid"] is False

    def test_1_individual_receipt_with_contact(self, client, session, issuer):
        """The order of a receipt to an individual has no company and shows in the contact's orders."""
        product = make_product(session)
        contact = client.post("/api/contacts", json={"first_name": "Lucía"}).json()
        assert contact["company"] is None
        invoice = issue_invoice(client, product, contact_id=contact["id"])
        assert invoice["contact"]["id"] == contact["id"]
        orders = client.get("/api/orders", params={"contact_id": contact["id"]}).json()["items"]
        assert [o["id"] for o in orders] == [invoice["order_id"]]
        assert orders[0]["company"] is None

    def test_2_company_receipt_rejects_a_contact(self, client, session, issuer):
        """Only receipts to an individual can be associated with a contact."""
        product = make_product(session)
        company = make_company(session, **BILLING)
        contact = make_contact(session, company)
        response = client.post("/api/invoices", json={
            "buyer_type": "empresa", "company_id": str(company.id), "contact_id": str(contact.id),
            "lines": [{"product_id": str(product.id), "description": "x", "unit": "kg",
                       "quantity": "1", "unit_price": "1"}],
        })
        assert response.status_code == 422

    def test_3_contact_can_be_set_later(self, client, session, issuer):
        """An issued receipt to an individual can be associated with any contact and detached again."""
        product = make_product(session)
        contact = make_contact(session, make_company(session))
        invoice = issue_invoice(client, product)
        url = f"/api/invoices/{invoice['id']}/contact"
        body = client.put(url, json={"contact_id": str(contact.id)}).json()
        assert body["contact"]["id"] == str(contact.id)
        assert body["order_id"] == invoice["order_id"]
        assert client.put(url, json={"contact_id": None}).json()["contact"] is None

    def test_4_order_without_company_can_be_edited(self, client, session, issuer):
        """The order of an individual receipt can be changed without giving it a company."""
        invoice = issue_invoice(client, make_product(session))
        response = client.patch(f"/api/orders/{invoice['order_id']}", json={"notes": "Recogido"})
        assert response.status_code == 200
        assert response.json()["notes"] == "Recogido"

    def test_5_voiding_the_invoice_cancels_its_order(self, client, session, issuer):
        """The order an invoice created is cancelled when the invoice is voided, so it is not a sale."""
        invoice = issue_invoice(client, make_product(session))
        assert client.post(f"/api/invoices/{invoice['id']}/void", json={"reason": "Error"}).status_code == 200
        assert client.get(f"/api/orders/{invoice['order_id']}").json()["status"] == "Cancelado"

    def test_6_an_order_still_invoiced_is_not_cancelled(self, client, session, issuer):
        """Voiding a rectification by differences leaves the order: its original still counts."""
        product = make_product(session)
        invoice = issue_invoice(client, product)
        difference = rectify(client, invoice, [kg_line(product, "12")]).json()
        assert client.post(f"/api/invoices/{difference['id']}/void", json={"reason": "Error"}).status_code == 200
        assert client.get(f"/api/orders/{invoice['order_id']}").json()["status"] != "Cancelado"

    def test_7_only_the_documents_in_force_are_listed(self, client, session, issuer):
        """The order lists the REAGP receipt, not the VDA receipt it covers nor rectified or difference documents."""
        product = make_product(session)
        document = issue_company_document(client, session, product, make_company(session, **BILLING))
        receipt = convert(client, document).json()

        def listed():
            """Numbers of the documents the order lists."""
            order = client.get(f"/api/orders/{receipt['order_id']}").json()
            return [i["invoice_number"] for i in order["invoices"]]

        assert listed() == [receipt["invoice_number"]]
        difference = rectify(client, receipt, [kg_line(product, "12")]).json()  # collected on the receipt
        assert listed() == [receipt["invoice_number"]]
        replacing = rectify(client, difference, [kg_line(product, "12")], customer_tax_id="B11111111").json()
        assert listed() == [replacing["invoice_number"]]


class TestInvoicePayment:
    """Tests for PUT /api/invoices/{id}/payment."""

    def test_0_mark_as_paid_and_back_to_pending(self, client, session, issuer):
        """Paying records one payment of the total; going back to pending removes it."""
        invoice = issue_invoice(client, make_product(session))
        url = f"/api/invoices/{invoice['id']}/payment"
        assert client.put(url, json={"paid": True}).json()["paid"] is True
        assert client.put(url, json={"paid": True}).json()["paid"] is True
        assert [float(a) for a in session.scalars(select(m.Payment.amount))] == [200]
        order = client.get(f"/api/orders/{invoice['order_id']}").json()
        assert order["invoices"][0]["paid"] is True
        assert client.put(url, json={"paid": False}).json()["paid"] is False
        assert session.scalars(select(m.Payment.amount)).all() == []
