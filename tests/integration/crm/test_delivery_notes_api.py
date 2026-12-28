"""Tests for the delivery notes endpoints (hojas de entrega of the truffle series)."""

from datetime import date

from sqlalchemy import func, select

from el_setero_manolo_app import models as m

from tests.utils.factories import make_company, make_order, make_product
from tests.utils.invoice_api import BILLING, deliver, invoice_notes, kg_line, order_line, void


class TestCreateDeliveryNote:
    """Tests for POST /api/delivery-notes."""

    def test_0_has_no_number_and_no_vat(self, client, session, issuer):
        """10 kg at 20 EUR: total 200 without VAT, no number, pending, with the company's billing data."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product, delivery_date="2026-12-03")
        assert note["total"] == "200.00"
        assert note["invoice"] is None and "invoice_number" not in note
        assert (note["delivery_date"], note["customer_name"], note["customer_tax_id"]) == (
            "2026-12-03", "Juan Autónomo", "X1234567L"
        )
        assert session.scalar(select(func.count()).select_from(m.Invoice)) == 0  # it is not a sale

    def test_1_new_company_is_created(self, client, session, issuer):
        """A delivery note may create its company, like an invoice."""
        product = make_product(session)
        new = {"name": "Restaurante Trufa", "type": ["restaurante"], "address": "Calle Real 2, Huesca",
               "billing_name": "Trufa Fina SL", "tax_id": "B11111111", "billing_address": "Calle Real 2, Huesca"}
        body = {"invoice_type": "Trufa", "new_company": new, "lines": [kg_line(product)]}
        response = client.post("/api/delivery-notes", json=body)
        assert response.status_code == 201, response.text
        assert response.json()["customer_name"] == "Trufa Fina SL"

    def test_2_only_series_with_delivery_notes(self, client, session, issuer):
        """A VDA delivery note is refused: only the series in [invoicing.delivery_notes] types have them."""
        company, product = make_company(session, **BILLING), make_product(session)
        body = {"invoice_type": "VDA", "company_id": str(company.id), "lines": [kg_line(product)]}
        assert client.post("/api/delivery-notes", json=body).status_code == 422

    def test_3_company_needs_billing_data(self, client, session, issuer):
        """A company without billing data cannot receive a delivery note."""
        company, product = make_company(session), make_product(session)
        body = {"invoice_type": "Trufa", "company_id": str(company.id), "lines": [kg_line(product)]}
        assert client.post("/api/delivery-notes", json=body).status_code == 422

    def test_4_pdf(self, client, session, issuer):
        """The PDF downloads with a name made of its date and customer."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product, delivery_date="2026-12-03")
        response = client.get(f"/api/delivery-notes/{note['id']}/pdf")
        assert response.status_code == 200 and response.content.startswith(b"%PDF")
        assert 'filename="Hoja-entrega-2026-12-03-Juan-Aut-nomo.pdf"' in response.headers["content-disposition"]


class TestInvoiceDeliveryNotes:
    """Tests for POST /api/delivery-notes/invoice."""

    def test_0_groups_several_notes_in_one_invoice(self, client, session, issuer):
        """Two notes become L-26-0001 with all their lines, 4 % VAT, the last delivery as operation date."""
        company, product = make_company(session, **BILLING), make_product(session)
        first = deliver(client, company, product, delivery_date="2026-12-10", quantity="5")
        second = deliver(client, company, product, delivery_date="2026-12-03")
        response = invoice_notes(client, [first, second], issue_date="2026-12-20", notes="Gracias")
        assert response.status_code == 201, response.text
        invoice = response.json()
        assert invoice["invoice_number"] == "L-26-0001" and invoice["invoice_type"] == "Trufa"
        assert [i["quantity"] for i in invoice["items"]] in (["10.000", "5.000"], ["10", "5"])  # oldest note first
        totals = invoice["totals"]
        assert (totals["taxable_base"], totals["vat_amount"], totals["total"]) == ("300.00", "12.00", "312.00")
        assert invoice["operation_date"] == "2026-12-10"
        assert invoice["notes"] == "Gracias"  # no note of the delivery dates (invoice_note is empty)
        assert sorted(n["delivery_date"] for n in invoice["delivery_notes"]) == ["2026-12-03", "2026-12-10"]
        pending = client.get("/api/delivery-notes", params={"pending": True}).json()
        assert pending["total"] == 0
        invoiced = client.get(f"/api/delivery-notes/{first['id']}").json()
        assert invoiced["invoice"]["invoice_number"] == "L-26-0001"

    def test_1_a_note_is_invoiced_once(self, client, session, issuer):
        """An invoiced note cannot be invoiced again (409) nor deleted (409)."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product)
        assert invoice_notes(client, [note]).status_code == 201
        assert invoice_notes(client, [note]).status_code == 409
        assert client.delete(f"/api/delivery-notes/{note['id']}").status_code == 409

    def test_2_only_notes_of_one_company(self, client, session, issuer):
        """Notes of two companies are not invoiced together, and nothing is numbered."""
        product = make_product(session)
        one = deliver(client, make_company(session, "Uno", **BILLING), product)
        other = deliver(client, make_company(session, "Otro", **{**BILLING, "tax_id": "B22222222"}), product)
        assert invoice_notes(client, [one, other]).status_code == 422
        assert session.scalar(select(func.count()).select_from(m.Invoice)) == 0
        assert invoice_notes(client, [one]).json()["invoice_number"] == f"L-{date.today():%y}-0001"

    def test_3_voiding_the_invoice_frees_the_notes(self, client, session, issuer):
        """After voiding the invoice its notes are pending again and go into the next invoice."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product)
        invoice = invoice_notes(client, [note]).json()
        assert void(client, invoice).status_code == 200
        assert client.get(f"/api/delivery-notes/{note['id']}").json()["invoice"] is None
        assert invoice_notes(client, [note]).json()["invoice_number"] == f"L-{date.today():%y}-0002"

    def test_4_pending_note_can_be_deleted(self, client, session, issuer):
        """A pending note is deleted and no longer listed."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product)
        assert client.delete(f"/api/delivery-notes/{note['id']}").status_code == 204
        assert client.get("/api/delivery-notes").json()["total"] == 0

    def test_5_list_filters_by_company(self, client, session, issuer):
        """The list can keep the notes of one company."""
        product = make_product(session)
        one = make_company(session, "Uno", **BILLING)
        deliver(client, one, product)
        deliver(client, make_company(session, "Otro", **{**BILLING, "tax_id": "B22222222"}), product)
        listed = client.get("/api/delivery-notes", params={"company_id": str(one.id)}).json()
        assert listed["total"] == 1 and listed["items"][0]["company_id"] == str(one.id)

    def test_6_delivery_dates_note_when_configured(self, client, session, issuer, monkeypatch):
        """With invoice_note set, the invoice notes start with the delivery dates."""
        from el_setero_manolo_app.config import settings
        monkeypatch.setitem(settings.invoicing.delivery_notes.as_dict(), "invoice_note", "Hojas de entrega del {dates}")
        company, product = make_company(session, **BILLING), make_product(session)
        notes = [deliver(client, company, product, delivery_date=d) for d in ("2026-12-10", "2026-12-03")]
        invoice = invoice_notes(client, notes, notes="Gracias").json()
        assert invoice["notes"] == "Hojas de entrega del 03/12/2026, 10/12/2026\nGracias"
        assert invoice_notes(client, [deliver(client, company, product)]).json()["notes"] == (
            f"Hojas de entrega del {date.today():%d/%m/%Y}"
        )

    def test_7_config_offers_delivery_notes_for_trufa(self, client):
        """The invoice form learns which series have delivery notes."""
        assert client.get("/api/invoices/config").json()["delivery_note_types"] == ["Trufa"]


class TestDeliverOrder:
    """Tests for the delivery notes made from an order."""

    def deliver_order(self, client, session, company, product, **overrides):
        """Create an order of 5 kg and deliver it at 20 EUR/kg; return (order, note)."""
        order = make_order(session, company, product)
        note = deliver(client, company, product, order_id=str(order.id), lines=[order_line(order, product)], **overrides)
        return order, note

    def test_0_links_the_order_and_its_price(self, client, session, issuer):
        """The order shows its note and gets its price, without VAT; it cannot be delivered nor invoiced again."""
        company, product = make_company(session, **BILLING), make_product(session)
        order, note = self.deliver_order(client, session, company, product)
        shown = client.get(f"/api/orders/{order.id}").json()
        assert shown["delivery_note"]["id"] == note["id"] and shown["invoices"] == []
        assert float(shown["items"][0]["agreed_unit_price_after_tax"]) == 20
        body = {"invoice_type": "Trufa", "company_id": str(company.id), "order_id": str(order.id),
                "lines": [order_line(order, product)]}
        assert client.post("/api/delivery-notes", json=body).status_code == 409
        assert client.post("/api/invoices", json=body).status_code == 409

    def test_1_invoicing_creates_no_other_order(self, client, session, issuer):
        """Two orders delivered and invoiced together: no new order, and both show the invoice."""
        company, product = make_company(session, **BILLING), make_product(session)
        pairs = [self.deliver_order(client, session, company, product) for _ in range(2)]
        invoice = invoice_notes(client, [note for _, note in pairs]).json()
        orders = client.get("/api/orders").json()
        assert orders["total"] == 2
        assert [[i["id"] for i in o["invoices"]] for o in orders["items"]] == [[invoice["id"]]] * 2

    def test_2_mixed_with_a_note_without_order(self, client, session, issuer):
        """Only the note made without an order gets a new one, with just its lines."""
        company, product = make_company(session, **BILLING), make_product(session)
        order, note = self.deliver_order(client, session, company, product)
        loose = deliver(client, company, product, quantity="3")
        assert invoice_notes(client, [note, loose]).status_code == 201
        orders = client.get("/api/orders").json()["items"]
        assert sorted([float(i["quantity"]) for i in o["items"]] for o in orders) == [[3.0], [5.0]]

    def test_3_voiding_keeps_the_order(self, client, session, issuer):
        """Voiding the invoice leaves the note pending and its order alive, ready to be invoiced again."""
        company, product = make_company(session, **BILLING), make_product(session)
        order, note = self.deliver_order(client, session, company, product)
        assert void(client, invoice_notes(client, [note]).json()).status_code == 200
        assert client.get(f"/api/orders/{order.id}").json()["status"] == "Nuevo"
        assert invoice_notes(client, [note]).status_code == 201

    def test_4_agreed_price_is_binding(self, client, session, issuer):
        """A note with another price than the agreed one, or for another company, is refused."""
        company, product = make_company(session, **BILLING), make_product(session)
        order = make_order(session, company, product)
        order.items[0].agreed_unit_price_after_tax = 30
        session.commit()
        body = {"invoice_type": "Trufa", "company_id": str(company.id), "order_id": str(order.id),
                "lines": [order_line(order, product)]}
        assert client.post("/api/delivery-notes", json=body).status_code == 422
        other = make_company(session, "Otro", **{**BILLING, "tax_id": "B22222222"})
        assert client.post("/api/delivery-notes", json={**body, "company_id": str(other.id)}).status_code == 422

    def test_6_agreed_price_has_no_vat(self, client, session, issuer):
        """An order agreed at 1060 EUR/kg is delivered at 1060 and its invoice adds the 4 % on top."""
        company, product = make_company(session, **BILLING), make_product(session)
        order = make_order(session, company, product, quantity="0.106")
        order.items[0].agreed_unit_price_after_tax = 1060
        session.commit()
        note = deliver(client, company, product, order_id=str(order.id),
                       lines=[order_line(order, product, "0.106", "1060")])
        assert note["total"] == "112.36"
        assert invoice_notes(client, [note]).json()["totals"]["total"] == "116.85"

    def test_5_deleting_the_note_frees_the_order(self, client, session, issuer):
        """Once its note is deleted the order can be delivered again."""
        company, product = make_company(session, **BILLING), make_product(session)
        order, note = self.deliver_order(client, session, company, product)
        assert client.delete(f"/api/delivery-notes/{note['id']}").status_code == 204
        assert client.get(f"/api/orders/{order.id}").json()["delivery_note"] is None
        deliver(client, company, product, order_id=str(order.id), lines=[order_line(order, product)])


class TestLinkOrder:
    """Tests for PUT /api/delivery-notes/{id}/order: a note made without its order."""

    def link(self, client, note, order):
        """Link `note` (API body) to `order`; return the response."""
        return client.put(f"/api/delivery-notes/{note['id']}/order", json={"order_id": str(order.id)})

    def test_0_the_order_shows_its_note(self, client, session, issuer):
        """Once linked, both show each other, the order gets the price and invoicing creates no other order."""
        company, product = make_company(session, **BILLING), make_product(session, species="Tuber melanosporum")
        order, note = make_order(session, company, product), deliver(client, company, product, quantity="5")
        assert note["order"] is None and note["items"][0]["species"] == "Tuber melanosporum"
        response = self.link(client, note, order)
        assert response.status_code == 200, response.text
        assert response.json()["order"]["id"] == str(order.id)
        assert client.get("/api/delivery-notes").json()["items"][0]["order"]["id"] == str(order.id)
        shown = client.get(f"/api/orders/{order.id}").json()
        assert shown["delivery_note"]["id"] == note["id"]
        assert shown["items"][0]["product_species"] == "Tuber melanosporum"
        assert float(shown["items"][0]["agreed_unit_price_after_tax"]) == 20
        invoice = invoice_notes(client, [note]).json()
        orders = client.get("/api/orders").json()
        assert orders["total"] == 1 and orders["items"][0]["invoices"][0]["id"] == invoice["id"]

    def test_1_agreed_price_is_binding(self, client, session, issuer):
        """A note at another price than the agreed one is refused and stays unlinked; at the same one it is linked."""
        company, product = make_company(session, **BILLING), make_product(session)
        order = make_order(session, company, product)
        order.items[0].agreed_unit_price_after_tax = 30
        session.commit()
        cheap = deliver(client, company, product, quantity="5")
        assert self.link(client, cheap, order).status_code == 422
        assert client.get(f"/api/orders/{order.id}").json()["delivery_note"] is None
        assert self.link(client, deliver(client, company, product, quantity="5", unit_price="30"), order).status_code == 200

    def test_2_only_a_free_order_of_the_same_company_and_product(self, client, session, issuer):
        """Another company or product is refused (422), and so is linking a note or an order twice (409)."""
        company, product = make_company(session, **BILLING), make_product(session)
        other = make_company(session, "Otro", **{**BILLING, "tax_id": "B22222222"})
        note = deliver(client, company, product)
        assert self.link(client, note, make_order(session, other, product)).status_code == 422
        assert self.link(client, note, make_order(session, company, make_product(session, "Otra"))).status_code == 422
        order = make_order(session, company, product)
        assert self.link(client, note, order).status_code == 200
        assert self.link(client, note, make_order(session, company, product)).status_code == 409
        assert self.link(client, deliver(client, company, product), order).status_code == 409

    def test_3_not_once_invoiced(self, client, session, issuer):
        """An invoiced note already has the order of its invoice."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product)
        assert invoice_notes(client, [note]).status_code == 201
        assert self.link(client, note, make_order(session, company, product)).status_code == 409
