"""Tests for the delivery notes endpoints (hojas de entrega of the truffle series)."""

from datetime import date

from sqlalchemy import func, select

from el_setero_manolo_app import models as m

from tests.utils.factories import make_company, make_product
from tests.utils.invoice_api import BILLING, deliver, invoice_notes, kg_line, void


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
        """Two notes become L-0001 with all their lines, 4 % VAT, the last delivery as operation date."""
        company, product = make_company(session, **BILLING), make_product(session)
        first = deliver(client, company, product, delivery_date="2026-12-10", quantity="5")
        second = deliver(client, company, product, delivery_date="2026-12-03")
        response = invoice_notes(client, [first, second], issue_date="2026-12-20", notes="Gracias")
        assert response.status_code == 201, response.text
        invoice = response.json()
        assert invoice["invoice_number"] == "L-0001" and invoice["invoice_type"] == "Trufa"
        assert [i["quantity"] for i in invoice["items"]] in (["10.000", "5.000"], ["10", "5"])  # oldest note first
        totals = invoice["totals"]
        assert (totals["taxable_base"], totals["vat_amount"], totals["total"]) == ("300.00", "12.00", "312.00")
        assert invoice["operation_date"] == "2026-12-10"
        assert invoice["notes"] == "Gracias"  # no note of the delivery dates (invoice_note is empty)
        assert sorted(n["delivery_date"] for n in invoice["delivery_notes"]) == ["2026-12-03", "2026-12-10"]
        pending = client.get("/api/delivery-notes", params={"pending": True}).json()
        assert pending["total"] == 0
        invoiced = client.get(f"/api/delivery-notes/{first['id']}").json()
        assert invoiced["invoice"]["invoice_number"] == "L-0001"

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
        assert invoice_notes(client, [one]).json()["invoice_number"] == "L-0001"

    def test_3_voiding_the_invoice_frees_the_notes(self, client, session, issuer):
        """After voiding the invoice its notes are pending again and go into the next invoice."""
        company, product = make_company(session, **BILLING), make_product(session)
        note = deliver(client, company, product)
        invoice = invoice_notes(client, [note]).json()
        assert void(client, invoice).status_code == 200
        assert client.get(f"/api/delivery-notes/{note['id']}").json()["invoice"] is None
        assert invoice_notes(client, [note]).json()["invoice_number"] == "L-0002"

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
