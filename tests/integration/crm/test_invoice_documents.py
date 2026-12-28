"""Tests for converting traceability documents into REAGP receipts, voiding and rectifying documents."""

from datetime import date

from sqlalchemy import select

import pytest

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import invoices as svc
from el_setero_manolo_app.crm.services.errors import InvalidReferenceError

from tests.utils.factories import make_company, make_contact, make_product
from tests.utils.invoice_api import (
    BILLING, convert, final_line, issue_company_document, issue_invoice, kg_line, rectify, void,
)
from tests.utils.pdf import pdf_text


def company_document(client, session, product, company=None, **overrides):
    """Issue a traceability document (plain VDA receipt) to a company with billing data; return its body."""
    company = company or make_company(session, "Bar Sol", **BILLING)
    return issue_company_document(client, session, product, company, **overrides)


def counted_total(client):
    """Sum of the totals of the listed documents that still count as sales."""
    items = client.get("/api/invoices", params={"page_size": 100}).json()["items"]
    return sum(float(i["totals"]["total"]) for i in items if i["status"] == "emitida")


class TestConvertToReagp:
    """Tests for POST /api/invoices/convert."""

    def test_0_single_document_keeps_its_number_as_traceability(self, client, session, issuer):
        """The receipt takes the company letter series and keeps the document number; the customer pays the same.

        The 20 EUR/kg agreed are final: base 182.21 + 12 % compensation 21.87 - 2 % IRPF 4.08 = 200.00.
        """
        document = company_document(client, session, make_product(session))
        response = convert(client, document)
        assert response.status_code == 201, response.text
        receipt = response.json()
        assert receipt["invoice_number"] == "A-0001"
        assert receipt["traceability_number"] == document["invoice_number"]
        assert receipt["totals"]["taxable_base"] == "182.21"
        assert receipt["totals"]["compensation_amount"] == "21.87"
        assert receipt["totals"]["withholding_amount"] == "4.08"
        assert receipt["totals"]["total"] == "200.00"
        assert [s["invoice_number"] for s in receipt["sources"]] == [document["invoice_number"]]
        source = client.get(f"/api/invoices/{document['id']}").json()
        assert source["status"] == "convertido"
        assert source["converted_into"]["invoice_number"] == "A-0001"
        assert source["convertible"] is False

    def test_1_the_sale_counts_once(self, client, session, issuer):
        """After converting, only the receipt counts: the document is not added again."""
        document = company_document(client, session, make_product(session))
        convert(client, document)
        assert counted_total(client) == 200.00

    def test_2_individual_document_needs_a_company(self, client, session, issuer):
        """A document to an individual is converted for the company given, which its order then shows."""
        document = issue_invoice(client, make_product(session))
        assert convert(client, document).status_code == 422
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = convert(client, document, company_id=str(company.id)).json()
        assert receipt["company_id"] == str(company.id)
        assert receipt["customer_tax_id"] == BILLING["tax_id"]
        order = client.get(f"/api/orders/{document['order_id']}").json()
        assert order["company"]["id"] == str(company.id)

    def test_3_document_cannot_be_converted_twice(self, client, session, issuer):
        """A converted document, or a REAGP receipt, cannot be converted (again)."""
        document = company_document(client, session, make_product(session))
        receipt = convert(client, document).json()
        assert convert(client, document).status_code == 422
        assert convert(client, receipt).status_code == 422

    def test_4_payments_move_to_the_receipt(self, client, session, issuer):
        """What the customer paid for the document is now paid towards the receipt, which is then fully paid."""
        document = company_document(client, session, make_product(session))
        client.put(f"/api/invoices/{document['id']}/payment", json={"paid": True})
        receipt = convert(client, document).json()
        payments = session.scalars(select(m.Payment)).all()
        assert [str(p.invoice_id) for p in payments] == [receipt["id"]]
        assert receipt["paid"] is True  # the receipt totals what was already collected
        assert receipt["outstanding_amount"] == "0.00"

    def test_5_list_filters_the_documents_still_to_convert(self, client, session, issuer):
        """With convertible=true only the traceability documents without REAGP receipt are listed."""
        product = make_product(session)
        company = make_company(session, "Bar Sol", **BILLING)
        converted = company_document(client, session, product, company)
        pending = company_document(client, session, product, company)
        convert(client, converted)
        items = client.get("/api/invoices", params={"convertible": "true"}).json()["items"]
        assert [i["id"] for i in items] == [pending["id"]]


class TestVoidInvoice:
    """Tests for POST /api/invoices/{id}/void."""

    def test_0_voided_document_keeps_its_number_and_stops_counting(self, client, session, issuer):
        """The document stays, with its reason, and no longer counts as a sale."""
        document = issue_invoice(client, make_product(session))
        body = void(client, document, "Cliente equivocado").json()
        assert body["status"] == "anulada" and body["void_reason"] == "Cliente equivocado"
        assert body["voided_at"] is not None
        assert counted_total(client) == 0
        assert client.get("/api/invoices").json()["total"] == 1

    def test_1_reason_is_required(self, client, session, issuer):
        """Voiding without a reason is refused."""
        document = issue_invoice(client, make_product(session))
        assert void(client, document, "").status_code == 422

    def test_2_only_issued_documents_without_payments(self, client, session, issuer):
        """A voided document cannot be voided again, nor one with payments."""
        product = make_product(session)
        document = issue_invoice(client, product)
        void(client, document)
        assert void(client, document).status_code == 409
        paid = issue_invoice(client, product)
        client.put(f"/api/invoices/{paid['id']}/payment", json={"paid": True})
        assert void(client, paid).status_code == 409

    def test_3_voiding_a_receipt_gives_its_documents_back(self, client, session, issuer):
        """The traceability documents of a voided receipt can be converted again."""
        document = company_document(client, session, make_product(session))
        receipt = convert(client, document).json()
        void(client, receipt)
        source = client.get(f"/api/invoices/{document['id']}").json()
        assert source["status"] == "emitida" and source["converted_into"] is None
        assert source["convertible"] is True
        assert convert(client, document).json()["invoice_number"] == "A-0002"

    def test_4_voided_pdf_says_so(self, client, session, issuer):
        """The PDF of a voided document is marked as such, with the reason."""
        document = issue_invoice(client, make_product(session))
        void(client, document, "Duplicado")
        text = pdf_text(client.get(f"/api/invoices/{document['id']}/pdf").content)
        assert "ANULADO" in text and "Duplicado" in text


class TestRectifyByDifferences:
    """Tests for POST /api/invoices/{id}/rectify when only prices or quantities change."""

    def test_0_price_change_issues_only_the_difference(self, client, session, issuer):
        """The new document takes off the old line and adds it at the new price; both documents count."""
        product = make_product(session)
        document = issue_invoice(client, product)
        response = rectify(client, document, [kg_line(product, "10", "18")])
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["invoice_number"] == f"R{document['issue_date'][:4]}-0001"
        assert body["rectification_type"] == "diferencias"
        assert body["rectified_invoice"]["invoice_number"] == document["invoice_number"]
        assert [(float(i["quantity"]), float(i["unit_price"])) for i in body["items"]] == [(-10, 20), (10, 18)]
        assert body["totals"]["total"] == "-20.00"
        original = detail(client, document)
        assert original["status"] == "emitida" and original["rectified_by"] is None
        assert [d["id"] for d in original["differences"]] == [body["id"]]
        assert original["due_amount"] == "180.00"
        assert [(float(i["quantity"]), float(i["unit_price"])) for i in original["current_items"]] == [(10, 18)]
        assert counted_total(client) == 180

    def test_1_quantity_change_adds_only_the_quantity(self, client, session, issuer):
        """Two more kilos at the same price: one line of 2 kg."""
        product = make_product(session)
        document = issue_invoice(client, product)
        body = rectify(client, document, [kg_line(product, "12")]).json()
        assert [(float(i["quantity"]), float(i["unit_price"])) for i in body["items"]] == [(2, 20)]
        assert detail(client, document)["due_amount"] == "240.00"

    def test_2_reagp_receipt_keeps_its_rates(self, client, session, issuer):
        """The compensation and the withholding of the original apply to the difference."""
        product = make_product(session)
        receipt = convert(client, company_document(client, session, product)).json()
        body = rectify(client, receipt, [final_line(product, "20")]).json()
        assert (body["compensation_rate"], body["withholding_rate"]) == (receipt["compensation_rate"], receipt["withholding_rate"])
        assert body["totals"]["total"] == receipt["totals"]["total"]  # the same 10 kg again
        assert body["customer_tax_id"] == receipt["customer_tax_id"]

    def test_3_it_is_collected_on_the_original(self, client, session, issuer):
        """Payments stay on the original, which owes the new amount; the difference takes no payments."""
        product = make_product(session)
        document = issue_invoice(client, product)
        client.put(f"/api/invoices/{document['id']}/payment", json={"paid": True})
        body = rectify(client, document, [kg_line(product, "10", "18")]).json()
        original = detail(client, document)
        assert original["paid"] is True and original["outstanding_amount"] == "-20.00"  # 20 to give back
        payment = client.post(f"/api/invoices/{body['id']}/payments", json={"amount": "1"})
        assert payment.status_code == 409
        assert detail(client, body)["outstanding_amount"] == "0"

    def test_4_only_the_last_document_is_rectified_or_voided(self, client, session, issuer):
        """Once rectified by differences, the original is neither rectified nor voided until the difference is voided."""
        product = make_product(session)
        document = issue_invoice(client, product)
        body = rectify(client, document, [kg_line(product, "10", "18")]).json()
        assert rectify(client, document, [kg_line(product, "10", "17")]).status_code == 409
        assert void(client, document).status_code == 409
        assert detail(client, document)["chain_end"]["id"] == body["id"]
        assert void(client, body).status_code == 200
        assert void(client, document).status_code == 200

    def test_5_voiding_the_difference_restores_the_amount(self, client, session, issuer):
        """Undoing a rectification by differences by voiding it leaves the original as it was."""
        product = make_product(session)
        document = issue_invoice(client, product)
        body = rectify(client, document, [kg_line(product, "10", "18")]).json()
        void(client, body)
        original = detail(client, document)
        assert original["differences"] == [] and original["due_amount"] == "200.00"
        assert counted_total(client) == 200

    def test_6_pdf_names_the_original_and_the_reason(self, client, session, issuer):
        """The PDF says it is by differences, with the original number and the reason."""
        product = make_product(session)
        document = issue_invoice(client, product)
        body = rectify(client, document, [kg_line(product, "10", "18")], reason="Peso corregido").json()
        text = pdf_text(client.get(f"/api/invoices/{body['id']}/pdf").content)
        assert document["invoice_number"] in text and "Peso corregido" in text
        assert "por diferencias" in text.lower()

    def test_7_reagp_receipt_ends_at_the_final_price(self, client, session, issuer):
        """Rectifying a REAGP receipt to 18 EUR/kg leaves the customer owing exactly 180 for its 10 kg."""
        product = make_product(session)
        receipt = convert(client, company_document(client, session, product)).json()
        response = rectify(client, receipt, [final_line(product, "10", "18")])
        assert response.status_code == 201, response.text
        assert detail(client, receipt)["due_amount"] == "180.00"

    def test_8_same_lines_are_refused(self, client, session, issuer):
        """Nothing to rectify when neither the lines nor the fiscal data change."""
        product = make_product(session)
        document = issue_invoice(client, product)
        assert rectify(client, document, [kg_line(product)]).status_code == 422

    def test_9_a_second_rectification_rectifies_the_first(self, client, session, issuer):
        """After +2 kg, a new price applies to the 12 kg; the later difference is voided first."""
        product = make_product(session)
        document = issue_invoice(client, product)
        first = rectify(client, document, [kg_line(product, "12")]).json()
        second = rectify(client, first, [kg_line(product, "12", "18")]).json()
        assert second["rectified_invoice"]["id"] == first["id"]
        assert [(float(i["quantity"]), float(i["unit_price"])) for i in second["items"]] == [(-12, 20), (12, 18)]
        assert detail(client, document)["due_amount"] == "216.00"
        assert void(client, first).status_code == 409
        assert void(client, second).status_code == 200

    def test_10_the_chain_is_collected_on_the_original(self, client, session, issuer):
        """Every difference of the chain adds to the original, and each one points to it and to the last."""
        product = make_product(session)
        document = issue_invoice(client, product)
        first = rectify(client, document, [kg_line(product, "12")]).json()
        second = rectify(client, first, [kg_line(product, "12", "18")]).json()
        third = rectify(client, second, [kg_line(product, "11", "18")]).json()
        assert [(float(i["quantity"]), float(i["unit_price"])) for i in third["items"]] == [(-1, 18)]
        original = detail(client, document)
        assert [d["id"] for d in original["differences"]] == [first["id"], second["id"], third["id"]]
        assert original["due_amount"] == "198.00" and original["chain_end"]["id"] == third["id"]
        assert [(float(i["quantity"]), float(i["unit_price"])) for i in original["current_items"]] == [(11, 18)]
        middle = detail(client, second)
        assert middle["collected_on"]["id"] == document["id"] and middle["current_total"] == "198.00"
        assert middle["chain_end"]["id"] == third["id"] and detail(client, third)["chain_end"] is None
        assert rectify(client, first, [kg_line(product, "10")]).status_code == 409
        assert counted_total(client) == 198

    def test_11_a_rectification_with_a_later_one_is_not_voided(self, client, session, issuer):
        """Voiding goes back from the last difference of the chain."""
        product = make_product(session)
        document = issue_invoice(client, product)
        first = rectify(client, document, [kg_line(product, "12")]).json()
        second = rectify(client, first, [kg_line(product, "14")]).json()
        assert void(client, first).status_code == 409
        assert void(client, second).status_code == 200
        assert detail(client, document)["due_amount"] == "240.00"
        assert detail(client, first)["chain_end"] is None


class TestRectifyVat:
    """Tests for POST /api/invoices/{id}/rectify with another VAT rate."""

    def test_0_replaces_the_invoice_at_the_new_rate(self, client, session, issuer):
        """10 kg at 20 EUR go from 4 % to 10 %: a full document at 220 EUR replaces the original."""
        product, company = make_product(session), make_company(session, **BILLING)
        invoice = issue_invoice(client, product, invoice_type="Trufa", buyer_type="empresa", company_id=str(company.id))
        assert invoice["totals"]["total"] == "208.00"
        client.put(f"/api/invoices/{invoice['id']}/payment", json={"paid": True})
        response = rectify(client, invoice, [kg_line(product)], vat_rate="0.10")
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["rectification_type"] == "sustitucion" and body["invoice_number"].startswith("LR-")
        assert (float(body["totals"]["vat_rate"]), body["totals"]["vat_amount"], body["totals"]["total"]) == (0.1, "20.00", "220.00")
        assert detail(client, invoice)["status"] == "rectificada"
        # A later correction keeps the new rate
        later = rectify(client, body, [kg_line(product, "11")]).json()
        assert later["rectification_type"] == "diferencias" and later["totals"]["total"] == "22.00"

    def test_1_the_same_rate_is_no_change(self, client, session, issuer):
        """Sending the rate it already has, with the same lines, leaves nothing to rectify."""
        product, company = make_product(session), make_company(session, **BILLING)
        invoice = issue_invoice(client, product, invoice_type="Trufa", buyer_type="empresa", company_id=str(company.id))
        assert rectify(client, invoice, [kg_line(product)], vat_rate="0.04").status_code == 422

    def test_2_refused_rates(self, client, session, issuer):
        """Only the configured rates are accepted, and never on a document without VAT."""
        product, company = make_product(session), make_company(session, **BILLING)
        invoice = issue_invoice(client, product, invoice_type="Trufa", buyer_type="empresa", company_id=str(company.id))
        assert rectify(client, invoice, [kg_line(product)], vat_rate="0.07").status_code == 422
        assert rectify(client, issue_invoice(client, product), [kg_line(product)], vat_rate="0.10").status_code == 422

    def test_3_preview_at_another_rate(self, client):
        """The preview totals the lines at the rate given instead of the one of the series."""
        body = client.post("/api/invoices/preview", json={
            "invoice_type": "Trufa", "vat_rate": "0.10", "lines": [{"quantity": "10", "unit_price": "20"}]}).json()
        assert body["total"] == "220.00"


class TestRectifyBySubstitution:
    """Tests for POST /api/invoices/{id}/rectify when the customer's fiscal data changes."""

    def test_0_new_document_replaces_the_original(self, client, session, issuer):
        """The rectifying document holds every line and the original stops counting."""
        product = make_product(session)
        document = company_document(client, session, product)
        body = rectify(client, document, [kg_line(product)], customer_tax_id="B11111111").json()
        assert body["rectification_type"] == "sustitucion"
        assert body["customer_tax_id"] == "B11111111" and body["totals"]["total"] == "200.00"
        original = detail(client, document)
        assert original["status"] == "rectificada"
        assert original["rectified_by"]["invoice_number"] == body["invoice_number"]
        assert counted_total(client) == 200

    def test_1_amounts_change_with_the_data(self, client, session, issuer):
        """A change of data and amount (mixed) is by substitution too, with the new lines."""
        product = make_product(session)
        document = company_document(client, session, product)
        body = rectify(client, document, [kg_line(product, "8")], customer_tax_id="B11111111").json()
        assert body["rectification_type"] == "sustitucion" and body["totals"]["total"] == "160.00"

    def test_2_payments_move_and_original_cannot_change_again(self, client, session, issuer):
        """Payments follow the rectifying document; a rectified document cannot be rectified or voided."""
        product = make_product(session)
        document = company_document(client, session, product)
        client.put(f"/api/invoices/{document['id']}/payment", json={"paid": True})
        body = rectify(client, document, [kg_line(product)], customer_tax_id="B11111111").json()
        assert body["paid"] is True
        assert rectify(client, document, [kg_line(product, "8")]).status_code == 409
        assert void(client, document).status_code == 409

    def test_3_voiding_the_rectifying_document_restores_the_original(self, client, session, issuer):
        """Undoing a rectification by voiding it makes the original count again."""
        product = make_product(session)
        document = company_document(client, session, product)
        body = rectify(client, document, [kg_line(product)], customer_tax_id="B11111111").json()
        void(client, body)
        assert detail(client, document)["status"] == "emitida"

    def test_4_it_replaces_the_whole_chain(self, client, session, issuer):
        """Rectifying the last difference with new data replaces the original and every difference."""
        product = make_product(session)
        document = company_document(client, session, product)
        first = rectify(client, document, [kg_line(product, "12")]).json()
        second = rectify(client, first, [kg_line(product, "14")]).json()
        body = rectify(client, second, [kg_line(product, "14")], customer_tax_id="B11111111").json()
        assert body["rectification_type"] == "sustitucion" and body["totals"]["total"] == "280.00"
        assert body["rectified_invoice"]["id"] == document["id"]
        assert {detail(client, d)["status"] for d in (document, first, second)} == {"rectificada"}
        assert counted_total(client) == 280
        void(client, body)
        assert {detail(client, d)["status"] for d in (document, first, second)} == {"emitida"}
        assert detail(client, document)["due_amount"] == "280.00"

    def test_5_it_names_every_document_it_replaces(self, client, session, issuer):
        """The substitution of a chain rectifies the original and its differences, and each one says by whom."""
        product = make_product(session)
        document = company_document(client, session, product)
        first = rectify(client, document, [kg_line(product, "12")]).json()
        body = rectify(client, first, [kg_line(product, "12")], customer_tax_id="B11111111").json()
        assert [d["id"] for d in body["replaced_documents"]] == [document["id"], first["id"]]
        assert detail(client, first)["rectified_by"]["id"] == body["id"]
        assert detail(client, document)["rectified_by"]["id"] == body["id"]
        links = next(h for h in detail(client, body)["history"] if h["id"] == body["id"])["links"]
        assert [(l["relation"], l["id"]) for l in links] == [("rectifica", document["id"]), ("rectifica", first["id"])]
        text = pdf_text(client.get(f"/api/invoices/{body['id']}/pdf").content)
        assert f"{document['invoice_number']}, {first['invoice_number']}" in text
        void(client, body)
        assert [d["id"] for d in detail(client, body)["replaced_documents"]] == [document["id"], first["id"]]
        assert detail(client, first)["rectified_by"] is None


def vda(sequence):
    """Number of the general VDA series issued this year with `sequence`."""
    return f"VDA{date.today().year}-{sequence:04d}"


def detail(client, invoice):
    """Read a document (API body) again."""
    return client.get(f"/api/invoices/{invoice['id']}").json()


def direct_receipt(client, product, company, **overrides):
    """Issue a REAGP receipt with its own traceability number to `company`; return its body."""
    return issue_invoice(client, product, buyer_type="empresa", reagp=True, company_id=str(company.id), **overrides)


class TestTicketSubstitution:
    """Tests for converting a ticket to an individual: a VDA receipt with the buyer's data replaces it."""

    def test_0_new_vda_receipt_with_the_next_number_and_notes(self, client, session, issuer):
        """The ticket is replaced by the next VDA number, with the company's data; both notes say which is which."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = convert(client, ticket, company_id=str(company.id)).json()
        assert receipt["traceability_number"] == vda(2)
        (document,) = receipt["sources"]
        new = detail(client, document)
        assert (new["invoice_number"], new["status"], new["customer_tax_id"]) == (vda(2), "convertido", BILLING["tax_id"])
        assert new["replaces"]["invoice_number"] == ticket["invoice_number"]
        assert f"Sustituye al recibo {ticket['invoice_number']}" in new["notes"]
        old = detail(client, ticket)
        assert old["status"] == "sustituido" and old["replaced_by"]["invoice_number"] == vda(2)
        assert f"Sustituido por el recibo {vda(2)}" in old["notes"]
        assert old["customer_name"] is None  # the ticket itself is never changed

    def test_1_replaced_ticket_is_not_listed_but_found(self, client, session, issuer):
        """Only the receipt is listed; searching the old ticket number finds it."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = convert(client, ticket, company_id=str(company.id)).json()
        assert [i["id"] for i in client.get("/api/invoices").json()["items"]] == [receipt["id"]]
        found = client.get("/api/invoices", params={"search": ticket["invoice_number"]}).json()["items"]
        assert [i["id"] for i in found] == [receipt["id"]]
        everything = client.get("/api/invoices", params={"include_superseded": "true"}).json()
        assert everything["total"] == 3

    def test_2_payments_move_to_the_receipt(self, client, session, issuer):
        """What was paid for the ticket ends up paid towards the receipt."""
        ticket = issue_invoice(client, make_product(session))
        client.put(f"/api/invoices/{ticket['id']}/payment", json={"paid": True})
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = convert(client, ticket, company_id=str(company.id)).json()
        assert [str(p.invoice_id) for p in session.scalars(select(m.Payment)).all()] == [receipt["id"]]
        assert receipt["paid"] is True

    def test_3_voiding_the_receipt_keeps_the_substitution(self, client, session, issuer):
        """The new VDA receipt becomes convertible again; the ticket stays replaced."""
        ticket = issue_invoice(client, make_product(session))
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = convert(client, ticket, company_id=str(company.id)).json()
        void(client, receipt)
        new = detail(client, receipt["sources"][0])
        assert (new["status"], new["convertible"]) == ("emitida", True)
        assert detail(client, ticket)["status"] == "sustituido"
        again = convert(client, new).json()
        assert again["traceability_number"] == new["invoice_number"]

    def test_4_suggested_company_is_the_one_of_the_contact(self, client, session, issuer):
        """A ticket of a contact that works for a company proposes that company for the REAGP receipt."""
        company = make_company(session, "Bar Sol", **BILLING)
        contact = make_contact(session, company)
        ticket = issue_invoice(client, make_product(session), contact_id=str(contact.id))
        assert ticket["suggested_company"] == {"id": str(company.id), "name": "Bar Sol"}
        assert issue_invoice(client, make_product(session, "Otro"))["suggested_company"] is None


class TestInvoiceHistory:
    """Tests for the history of a document and the list of final documents."""

    def test_0_history_tells_the_whole_story_newest_first(self, client, session, issuer):
        """Ticket -> VDA receipt with data -> REAGP receipt -> rectification by differences and its new VDA."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = convert(client, ticket, company_id=str(company.id)).json()
        rectifying = rectify(client, receipt, [final_line(product, "8")]).json()
        history = detail(client, rectifying)["history"]
        story = [(h["invoice_number"], h["kind"]) for h in history]
        assert story == [
            (rectifying["invoice_number"], "rectificativo"),
            (vda(3), "trazabilidad_rectificativa"),
            (receipt["invoice_number"], "recibo_reagp"),
            (vda(2), "recibo_vda_empresa"),
            (ticket["invoice_number"], "recibo_vda"),
        ]
        assert [h["current"] for h in history] == [True, False, False, False, False]
        links = {h["invoice_number"]: [(l["relation"], l["invoice_number"]) for l in h["links"]] for h in history}
        assert links[rectifying["invoice_number"]] == [
            ("rectifica", receipt["invoice_number"]), ("trazabilidad", vda(3)),
        ]
        assert links[vda(3)] == [("rectifica", vda(2))]
        assert links[receipt["invoice_number"]] == [("trazabilidad", vda(2))]
        assert links[vda(2)] == [("sustituye", ticket["invoice_number"])]
        assert links[ticket["invoice_number"]] == []

    def test_1_every_document_shows_the_same_story(self, client, session, issuer):
        """The ticket's page shows the later documents too, marking the ticket as the current one."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        receipt = convert(client, ticket, company_id=str(make_company(session, "Bar Sol", **BILLING).id)).json()
        history = detail(client, ticket)["history"]
        assert [h["invoice_number"] for h in history] == [receipt["invoice_number"], vda(2), ticket["invoice_number"]]
        assert [h["current"] for h in history] == [False, False, True]

    def test_2_a_lone_document_has_only_itself(self, client, session, issuer):
        """With no related documents the story is the document alone."""
        document = issue_invoice(client, make_product(session))
        assert [h["id"] for h in detail(client, document)["history"]] == [document["id"]]

    def test_3_list_shows_only_final_documents(self, client, session, issuer):
        """Issued and voided documents are listed; rectified ones only with include_superseded."""
        product = make_product(session)
        rectified = company_document(client, session, product)
        voided = issue_invoice(client, product)
        void(client, voided)
        rectifying = rectify(client, rectified, [kg_line(product)], customer_tax_id="B11111111").json()
        listed = {i["id"] for i in client.get("/api/invoices").json()["items"]}
        assert listed == {voided["id"], rectifying["id"]}
        assert client.get("/api/invoices", params={"include_superseded": "true"}).json()["total"] == 3

    def test_4_a_receipt_shows_its_own_traceability_document(self, client, session, issuer):
        """A REAGP receipt issued with its own traceability number shows it as an earlier step."""
        product = make_product(session)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        history = detail(client, receipt)["history"]
        assert [(h["invoice_number"], h["kind"], h["status"]) for h in history] == [
            (receipt["invoice_number"], "recibo_reagp", "emitida"),
            (vda(1), "trazabilidad_propia", "convertido"),
        ]
        assert history[1]["id"] is None and history[1]["current"] is False
        assert [(l["relation"], l["id"]) for l in history[1]["links"]] == [("emitido_con", receipt["id"])]
        assert [(l["relation"], l["invoice_number"], l["id"]) for l in history[0]["links"]] == [
            ("trazabilidad", vda(1), None),
        ]

    def test_5_a_new_traceability_number_replaces_the_previous_one(self, client, session, issuer):
        """A quantity change gives the rectification a new number; the first one is no longer in use."""
        product = make_product(session)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        rectifying = rectify(client, receipt, [kg_line(product, "8")]).json()
        history = detail(client, receipt)["history"]
        assert [(h["invoice_number"], h["kind"], h["status"]) for h in history] == [
            (rectifying["invoice_number"], "rectificativo", "emitida"),
            (rectifying["traceability_number"], "trazabilidad_propia", "convertido"),
            (receipt["invoice_number"], "recibo_reagp", "emitida"),
            (vda(1), "trazabilidad_propia", "rectificada"),
        ]


def fiscal_alerts(client):
    """Numbers of the documents with a fiscal change alert."""
    return [a["invoice"]["invoice_number"] for a in client.get("/api/invoices/fiscal-alerts").json()]


class TestFiscalChangeAlerts:
    """Tests for GET /api/invoices/fiscal-alerts and POST /api/invoices/{id}/fiscal-alert/dismiss."""

    def test_0_one_alert_per_document_with_the_old_data(self, client, session, issuer):
        """Changing the company's fiscal data raises an alert for each of its issued documents."""
        product, company = make_product(session), make_company(session, "Bar Sol", **BILLING)
        first, second = direct_receipt(client, product, company), direct_receipt(client, product, company)
        assert fiscal_alerts(client) == []
        client.patch(f"/api/companies/{company.id}", json={"tax_id": "B22222222"})
        alerts = client.get("/api/invoices/fiscal-alerts").json()
        assert [a["invoice"]["id"] for a in alerts] == [first["id"], second["id"]]
        assert alerts[0]["company_name"] == "Bar Sol"
        assert (alerts[0]["printed"]["tax_id"], alerts[0]["current"]["tax_id"]) == (BILLING["tax_id"], "B22222222")

    def test_1_dismissed_until_the_data_change_again(self, client, session, issuer):
        """"No rectificar" hides the alert; another change of the data brings it back."""
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, make_product(session), company)
        client.patch(f"/api/companies/{company.id}", json={"billing_address": "Calle Nueva 1"})
        assert client.post(f"/api/invoices/{receipt['id']}/fiscal-alert/dismiss").status_code == 204
        assert fiscal_alerts(client) == []
        client.patch(f"/api/companies/{company.id}", json={"billing_address": "Calle Nueva 2"})
        assert fiscal_alerts(client) == [receipt["invoice_number"]]

    def test_2_rectifying_with_the_new_data_clears_it(self, client, session, issuer):
        """The rectification by substitution with the company's data leaves no alert."""
        product, company = make_product(session), make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, product, company)
        client.patch(f"/api/companies/{company.id}", json={"tax_id": "B22222222"})
        body = rectify(client, receipt, [kg_line(product)], customer_tax_id="B22222222").json()
        assert body["rectification_type"] == "sustitucion"
        assert fiscal_alerts(client) == []

    def test_3_only_the_last_document_of_a_chain(self, client, session, issuer):
        """With a rectification by differences, the alert is on it: it is the one to rectify."""
        product, company = make_product(session), make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, product, company)
        difference = rectify(client, receipt, [kg_line(product, "12")]).json()
        client.patch(f"/api/companies/{company.id}", json={"tax_id": "B22222222"})
        assert fiscal_alerts(client) == [difference["invoice_number"]]

    def test_4_data_chosen_in_a_rectification_raise_no_alert(self, client, session, issuer):
        """Rectifying with other data than the company's (without saving them) is not flagged again."""
        product, company = make_product(session), make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, product, company)
        rectify(client, receipt, [kg_line(product)], customer_tax_id="B11111111")
        assert fiscal_alerts(client) == []

    def test_5_nothing_to_dismiss_when_the_data_match(self, client, session, issuer):
        """A document with the company's current data has no alert to dismiss."""
        receipt = direct_receipt(client, make_product(session), make_company(session, "Bar Sol", **BILLING))
        assert client.post(f"/api/invoices/{receipt['id']}/fiscal-alert/dismiss").status_code == 409


class TestFiscalDataChange:
    """Tests for detecting changed fiscal data and rectifying it."""

    def test_0_issued_document_flags_changed_company_data(self, client, session, issuer):
        """Editing the company's fiscal data flags its issued documents, with the data of today."""
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, make_product(session), company)
        assert receipt["fiscal_data_changed"] is False
        client.patch(f"/api/companies/{company.id}", json={"billing_address": "Calle Nueva 1"})
        body = detail(client, receipt)
        assert body["fiscal_data_changed"] is True
        assert body["current_fiscal_data"]["address"] == "Calle Nueva 1"
        assert body["customer_address"] == BILLING["billing_address"]

    def test_1_rectification_changes_only_the_document(self, client, session, issuer):
        """New fiscal data goes on the rectifying document; the company record stays as it was."""
        product = make_product(session)
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, product, company)
        response = client.post(f"/api/invoices/{receipt['id']}/rectify", json={
            "reason": "NIF mal puesto", "lines": [kg_line(product)], "customer_tax_id": "B11111111",
        })
        assert response.status_code == 201, response.text
        body = response.json()
        assert (body["customer_tax_id"], body["customer_name"]) == ("B11111111", BILLING["billing_name"])
        session.refresh(company)
        assert company.tax_id == BILLING["tax_id"]
        assert body["fiscal_data_changed"] is True  # the document no longer matches the record

    def test_2_rectification_can_update_the_company(self, client, session, issuer):
        """With update_client the company record gets the new data, so nothing is flagged."""
        product = make_product(session)
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, product, company)
        body = client.post(f"/api/invoices/{receipt['id']}/rectify", json={
            "reason": "Cambio de titular", "lines": [kg_line(product)], "customer_name": "Ana Nueva",
            "customer_tax_id": "B11111111", "customer_address": "Calle Nueva 1", "update_client": True,
        }).json()
        session.refresh(company)
        assert (company.billing_name, company.tax_id, company.billing_address) == (
            "Ana Nueva", "B11111111", "Calle Nueva 1")
        assert body["fiscal_data_changed"] is False

    def test_3_tickets_carry_no_fiscal_data(self, client, session, issuer):
        """A ticket to an individual cannot be rectified with fiscal data."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        response = client.post(f"/api/invoices/{ticket['id']}/rectify", json={
            "reason": "x", "lines": [kg_line(product)], "customer_tax_id": "B1"})
        assert response.status_code == 422

    def test_4_update_needs_another_company_tax_id_free(self, client, session, issuer):
        """Saving a NIF/CIF that another company has is a conflict."""
        product = make_product(session)
        company = make_company(session, "Bar Sol", **BILLING)
        make_company(session, "Bar Luna", **{**BILLING, "tax_id": "B999"})
        receipt = direct_receipt(client, product, company)
        response = client.post(f"/api/invoices/{receipt['id']}/rectify", json={
            "reason": "x", "lines": [kg_line(product)], "customer_tax_id": "B999", "update_client": True})
        assert response.status_code == 409


class TestClientRectificationSeries:
    """Tests for the rectifying series of each customer."""

    def test_0_each_company_has_its_own_rectifying_series(self, client, session, issuer):
        """Rectifications are numbered RA-0001, RB-0001, RA-0002: never shared between customers."""
        product = make_product(session)
        first = make_company(session, "Bar Sol", **BILLING)
        second = make_company(session, "Bar Luna", **{**BILLING, "tax_id": "B999"})
        receipts = [direct_receipt(client, product, company, traceability=False) for company in (first, second, first)]
        numbers = [rectify(client, r, [kg_line(product, "9")]).json()["invoice_number"] for r in receipts]
        assert numbers == ["RA-0001", "RB-0001", "RA-0002"]

    def test_1_tickets_keep_the_yearly_series(self, client, session, issuer):
        """A ticket to an individual has no customer series: R<year>-0001."""
        product = make_product(session)
        body = rectify(client, issue_invoice(client, product), [kg_line(product, "9")]).json()
        assert body["invoice_number"] == f"R{date.today().year}-0001"

    def test_2_company_letters_skip_the_reserved_prefix(self, client, session, issuer):
        """After the letter Q the next company gets S: R is kept for the rectifying series."""
        make_company(session, "Bar Q", receipt_series=17)
        company = make_company(session, "Bar Sol", **BILLING)
        receipt = direct_receipt(client, make_product(session), company, traceability=False)
        assert receipt["invoice_number"] == "S-0001"


class TestReagpRectifyTraceability:
    """Tests for the traceability document when a REAGP receipt is rectified."""

    def test_0_price_change_issues_no_traceability_document(self, client, session, issuer):
        """Only prices change: the goods are the same, so the original traceability document stands."""
        product = make_product(session)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        body = rectify(client, receipt, [final_line(product, "10", "18")]).json()
        assert body["traceability_number"] is None
        assert detail(client, receipt)["traceability_number"] == vda(1)

    def test_1_quantity_change_issues_a_new_traceability_document(self, client, session, issuer):
        """A new weight needs a new traceability number, which names the one it rectifies."""
        product = make_product(session)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        body = rectify(client, receipt, [kg_line(product, "8")]).json()  # issued at a base price of 20
        assert [float(i["quantity"]) for i in body["items"]] == [-2]
        assert body["traceability_number"] == vda(2)
        text = pdf_text(client.get(f"/api/invoices/{body['id']}/traceability").content)
        assert vda(1) in text and vda(2) in text
        assert "8 kg" in text and "-2" not in text  # all the goods, not the difference

    def test_2_fiscal_change_issues_a_new_traceability_document(self, client, session, issuer):
        """The buyer's data is printed on the traceability document too."""
        product = make_product(session)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        body = client.post(f"/api/invoices/{receipt['id']}/rectify", json={
            "reason": "NIF", "lines": [kg_line(product)], "customer_tax_id": "B11111111"}).json()
        assert body["traceability_number"] == vda(2)

    def test_3_converted_receipt_gets_a_rectifying_vda_receipt(self, client, session, issuer):
        """The VDA receipt it covers is rectified by a new one (next number) with the right lines."""
        product = make_product(session)
        document = company_document(client, session, product)
        receipt = convert(client, document).json()
        body = rectify(client, receipt, [final_line(product, "8")]).json()
        (new,) = body["sources"]
        new = detail(client, new)
        assert (new["invoice_number"], new["status"], body["traceability_number"]) == (vda(2), "convertido", vda(2))
        assert new["rectified_invoice"]["invoice_number"] == document["invoice_number"]
        assert [i["quantity"] for i in new["items"]] == ["8.000"]  # all the goods
        assert new["totals"]["total"] == "160.00"  # what they cost, without REAGP amounts
        assert detail(client, document)["status"] == "rectificada"

    def test_4_price_change_keeps_the_covered_document(self, client, session, issuer):
        """A converted receipt rectified only in price still covers its VDA receipt."""
        product = make_product(session)
        document = company_document(client, session, product)
        receipt = convert(client, document).json()
        body = rectify(client, receipt, [final_line(product, "10", "18")]).json()
        assert body["sources"] == []
        source = detail(client, document)
        assert source["status"] == "convertido" and source["converted_into"]["id"] == receipt["id"]

    def test_5_voiding_the_rectification_restores_everything(self, client, session, issuer):
        """The new VDA receipt is voided and the original receipt covers its document again."""
        product = make_product(session)
        document = company_document(client, session, product)
        receipt = convert(client, document).json()
        body = rectify(client, receipt, [kg_line(product, "8")]).json()
        assert void(client, body).status_code == 200
        assert detail(client, body["sources"][0])["status"] == "anulada"
        assert detail(client, document)["status"] == "convertido"
        restored = detail(client, receipt)
        assert restored["status"] == "emitida" and restored["traceability_number"] == document["invoice_number"]

    def test_6_a_second_quantity_change_rectifies_the_last_vda_receipt(self, client, session, issuer):
        """Each new VDA receipt rectifies the previous one; voiding the last one restores the previous."""
        product = make_product(session)
        document = company_document(client, session, product)
        receipt = convert(client, document).json()
        first = rectify(client, receipt, [final_line(product, "8")]).json()
        second = rectify(client, first, [final_line(product, "6")]).json()
        newest = detail(client, second["sources"][0])
        assert newest["rectified_invoice"]["id"] == first["sources"][0]["id"]
        assert [i["quantity"] for i in newest["items"]] == ["6.000"]
        assert detail(client, first["sources"][0])["status"] == "rectificada"
        void(client, second)
        assert detail(client, first["sources"][0])["status"] == "convertido"

    def test_7_substitution_replaces_the_traceability_of_the_last_difference(self, client, session, issuer):
        """After a quantity change, new fiscal data replace the traceability number of that rectification."""
        product = make_product(session)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        first = rectify(client, receipt, [kg_line(product, "8")]).json()
        body = rectify(client, first, [kg_line(product, "8")], customer_tax_id="B11111111").json()
        assert body["traceability_number"] not in (None, first["traceability_number"])
        text = pdf_text(client.get(f"/api/invoices/{body['id']}/traceability").content)
        assert first["traceability_number"] in text and receipt["traceability_number"] not in text


def reagp_without_traceability(client, product, company, final_price="20"):
    """Issue a REAGP receipt without traceability for 10 kg at `final_price` to `company`; return its body."""
    return issue_invoice(client, product, buyer_type="empresa", reagp=True, traceability=False,
                         company_id=str(company.id), lines=[final_line(product, "10", final_price)])


class TestLinkTraceability:
    """Tests for linking a VDA receipt to a REAGP receipt issued without traceability (exceptional fix)."""

    def test_0_ticket_becomes_the_traceability_document(self, client, session, issuer):
        """The ticket stops counting, the receipt takes its number and the ticket moves to the receipt's order."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        receipt = reagp_without_traceability(client, product, make_company(session, "Bar Sol", **BILLING))
        assert counted_total(client) == 400
        changes, former = svc.link_traceability(session, ticket["invoice_number"], receipt["invoice_number"])
        session.commit()
        assert changes and str(former) == ticket["order_id"]
        assert detail(client, ticket)["status"] == "convertido"
        assert detail(client, ticket)["order_id"] == receipt["order_id"]
        linked = detail(client, receipt)
        assert linked["traceability_number"] == ticket["invoice_number"]
        assert [s["id"] for s in linked["sources"]] == [ticket["id"]]
        assert counted_total(client) == 200

    def test_1_payments_move_to_the_receipt(self, client, session, issuer):
        """What was collected on the ticket is collected on the receipt."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        client.put(f"/api/invoices/{ticket['id']}/payment", json={"paid": True})
        receipt = reagp_without_traceability(client, product, make_company(session, "Bar Sol", **BILLING))
        svc.link_traceability(session, ticket["invoice_number"], receipt["invoice_number"])
        session.commit()
        assert detail(client, receipt)["paid"] is True

    def test_2_totals_must_match(self, client, session, issuer):
        """Documents with different totals are not the same sale."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        receipt = reagp_without_traceability(client, product, make_company(session, "Bar Sol", **BILLING), "18")
        with pytest.raises(InvalidReferenceError):
            svc.link_traceability(session, ticket["invoice_number"], receipt["invoice_number"])

    def test_3_receipt_must_lack_traceability(self, client, session, issuer):
        """A REAGP receipt that already has a traceability document is refused."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        receipt = direct_receipt(client, product, make_company(session, "Bar Sol", **BILLING))
        with pytest.raises(InvalidReferenceError):
            svc.link_traceability(session, ticket["invoice_number"], receipt["invoice_number"])

    def test_4_a_few_cents_of_difference_are_accepted(self, client, session, issuer):
        """A receipt a few cents below the ticket (older rounding) is linked, with a warning."""
        product = make_product(session)
        ticket = issue_invoice(client, product)
        receipt = reagp_without_traceability(client, product, make_company(session, "Bar Sol", **BILLING), "19.996")
        assert receipt["totals"]["total"] == "199.96"
        changes, _ = svc.link_traceability(session, ticket["invoice_number"], receipt["invoice_number"])
        assert any("difieren en -0.04" in change for change in changes)
