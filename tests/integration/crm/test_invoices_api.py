"""Tests for the invoices endpoints."""

import uuid
from datetime import date

from sqlalchemy import func, select, text

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services import invoices as invoices_service
from el_setero_manolo_app.crm.services.errors import EmailError

from tests.utils.factories import make_company, make_order, make_product
from tests.utils.invoice_api import issue_invoice

NEW_COMPANY = {
    "name": "Frutería La Era", "type": ["frutería"], "address": "Calle Mayor 1, Algeciras",
    "billing_name": "Pedro Pérez García", "tax_id": "12345678Z",
    "billing_address": "Calle Mayor 1, Algeciras",
}


def line(product, **overrides):
    """Return an invoice line for `product` (10 kg at 20 EUR/kg unless overridden)."""
    data = {"product_id": str(product.id), "description": "Boletus frescos", "unit": "kg",
            "quantity": "10", "unit_price": "20"}
    data.update(overrides)
    return data


def billed_company(session, name="Frutería La Era", **overrides):
    """Insert a company that has complete billing data."""
    data = {"billing_name": "Juan Autónomo", "tax_id": "X1234567L", "billing_address": "Calle Sol 5, Cádiz"}
    data.update(overrides)
    return make_company(session, name, **data)


# A document to a company is always a REAGP receipt; without traceability it uses no VDA number
COMPANY_RECEIPT = {"reagp": True, "traceability": False}


def payload(product, **overrides):
    """Return a valid request of a REAGP receipt (no traceability) that creates a new company."""
    data = {"invoice_type": "VDA", "new_company": NEW_COMPANY, "lines": [line(product)], **COMPANY_RECEIPT}
    data.update(overrides)
    return data


def company_request(company, product, **overrides):
    """Return a valid request of a REAGP receipt (no traceability) to an existing company."""
    return {"company_id": str(company.id), "lines": [line(product)], **COMPANY_RECEIPT, **overrides}


def ticket_request(product, **overrides):
    """Return a valid request of a VDA ticket to an individual."""
    return {"invoice_type": "VDA", "buyer_type": "particular", "lines": [line(product)], **overrides}


class TestCreateInvoice:
    """Tests for POST /api/invoices."""

    def test_0_new_company_is_created_with_the_invoice(self, client, session, issuer):
        """A new company is stored with all its fields and billing data, and the invoice copies the billing data."""
        product = make_product(session)
        response = client.post("/api/invoices", json=payload(product))
        assert response.status_code == 201
        body = response.json()
        assert body["invoice_number"] == "A-0001"
        assert body["status"] == "emitida"
        assert body["customer_name"] == "Pedro Pérez García"
        assert body["customer_tax_id"] == "12345678Z"
        assert body["customer_address"] == "Calle Mayor 1, Algeciras"
        assert body["created_by"] == "laura@example.com"
        totals = body["totals"]
        assert (totals["taxable_base"], totals["vat_amount"], totals["total"]) == ("200.00", "0.00", "219.52")  # VDA has no VAT
        assert body["items"][0]["tax_rate"] in ("0", "0.0000")
        company = session.scalar(select(m.Company).where(m.Company.id == uuid.UUID(body["company_id"])))
        assert company.name == "Frutería La Era" and company.type == ["frutería"]
        assert company.billing_name == "Pedro Pérez García"
        assert session.scalar(select(func.count()).select_from(m.Contact)) == 0  # no contact is involved

    def test_1_existing_company_uses_its_billing_data_not_its_name(self, client, session, issuer):
        """A fruit shop run by a self-employed person is invoiced under the owner's name."""
        company = billed_company(session, "Frutería La Era")
        product = make_product(session)
        body = client.post("/api/invoices", json=company_request(company, product)).json()
        assert body["customer_name"] == "Juan Autónomo"
        assert body["customer_tax_id"] == "X1234567L"
        assert body["customer_address"] == "Calle Sol 5, Cádiz"
        assert session.scalar(select(func.count()).select_from(m.Company)) == 1

    def test_2_snapshot_survives_company_edits(self, client, session, issuer):
        """Editing the company afterwards does not change an issued invoice."""
        company = billed_company(session)
        product = make_product(session)
        created = client.post("/api/invoices", json=company_request(company, product)).json()
        client.patch(f"/api/companies/{company.id}", json={"billing_name": "Otro Dueño", "billing_address": "Otra calle"})
        invoice = client.get(f"/api/invoices/{created['id']}").json()
        assert invoice["customer_name"] == "Juan Autónomo"
        assert invoice["customer_address"] == "Calle Sol 5, Cádiz"

    def test_3_existing_company_without_billing_data_is_rejected(self, client, session, issuer):
        """The error names every missing billing field."""
        company = make_company(session, billing_name="Solo nombre")
        product = make_product(session)
        response = client.post("/api/invoices", json=company_request(company, product))
        assert response.status_code == 422
        assert "dirección fiscal" in response.json()["detail"] and "NIF/CIF" in response.json()["detail"]

    def test_4_new_company_requires_company_and_billing_fields(self, client, session, issuer):
        """Without type, name, address or any fiscal field a new company is rejected."""
        product = make_product(session)
        for missing in ("type", "billing_name", "address", "tax_id", "name"):
            company = {k: v for k, v in NEW_COMPANY.items() if k != missing}
            if missing == "address":
                company.pop("billing_address", None)  # the billing address would fall back to the address
            response = client.post("/api/invoices", json=payload(product, new_company=company))
            assert response.status_code == 422, missing
        assert session.scalar(select(func.count()).select_from(m.Company)) == 0

    def test_5_exactly_one_of_company_or_new_company(self, client, session, issuer):
        """Sending both or neither is rejected."""
        company = billed_company(session)
        product = make_product(session)
        both = payload(product, company_id=str(company.id))
        neither = {"lines": [line(product)]}
        assert client.post("/api/invoices", json=both).status_code == 422
        assert client.post("/api/invoices", json=neither).status_code == 422

    def test_6_numbers_are_correlative(self, client, session, issuer):
        """Consecutive invoices of the same series and year get 0001, 0002, 0003."""
        company = billed_company(session)
        product = make_product(session)
        numbers = [
            client.post("/api/invoices", json=company_request(company, product)).json()["invoice_number"]
            for _ in range(3)
        ]
        assert [n[-4:] for n in numbers] == ["0001", "0002", "0003"]

    def test_7_sequence_restarts_each_year(self, client, session, issuer):
        """A new year starts again at 0001 inside the general series."""
        product = make_product(session)
        send = lambda day: client.post("/api/invoices", json=ticket_request(product, issue_date=day)).json()
        assert send("2026-12-31")["invoice_number"] == "VDA2026-0001"
        assert send("2027-01-01")["invoice_number"] == "VDA2027-0001"

    def test_8_dates_default_to_today_and_can_be_set(self, client, session, issuer):
        """Issue and operation dates are today unless given."""
        company = billed_company(session)
        product = make_product(session)
        default = client.post("/api/invoices", json=company_request(company, product)).json()
        assert default["issue_date"] == default["operation_date"] == date.today().isoformat()
        explicit = client.post("/api/invoices", json=company_request(
            company, product, issue_date="2026-11-10", operation_date="2026-11-05")).json()
        assert explicit["issue_date"] == "2026-11-10" and explicit["operation_date"] == "2026-11-05"

    def test_9_product_is_mandatory_and_must_exist(self, client, session, issuer):
        """Lines without product (or with an unknown one) are rejected; the product name is copied."""
        company = billed_company(session)
        product = make_product(session, "Boletus edulis")
        no_product = {k: v for k, v in line(product).items() if k != "product_id"}
        assert client.post("/api/invoices", json=company_request(company, product, lines=[no_product])).status_code == 422
        unknown = line(product, product_id=str(uuid.uuid4()))
        assert client.post("/api/invoices", json=company_request(company, product, lines=[unknown])).status_code == 422
        ok = client.post("/api/invoices", json=company_request(company, product)).json()
        assert ok["items"][0]["product_name"] == "Boletus edulis"

    def test_10_disabled_type_is_rejected(self, client, session, issuer):
        """Agrario and Empresa exist in the model but cannot be issued yet."""
        product = make_product(session)
        assert client.post("/api/invoices", json=payload(product, invoice_type="Agrario")).status_code == 422
        config = client.get("/api/invoices/config").json()
        assert config["enabled_types"] == ["VDA", "Trufa"] and float(config["vat_rate"]) == 0.10
        assert float(config["vat_rates"]["VDA"]) == 0 and float(config["vat_rates"]["Agrario"]) == 0.10

    def test_11_line_validation(self, client, session, issuer):
        """No lines or a zero quantity are rejected."""
        product = make_product(session)
        assert client.post("/api/invoices", json=payload(product, lines=[])).status_code == 422
        assert client.post("/api/invoices", json=payload(product, lines=[line(product, quantity="0")])).status_code == 422

    def test_12_duplicate_tax_id_for_new_company_is_409(self, client, session, issuer):
        """A new company whose NIF/CIF already exists must be selected instead."""
        make_company(session, "Ya existe", tax_id="B999")
        product = make_product(session)
        response = client.post("/api/invoices", json=payload(product, new_company={**NEW_COMPANY, "tax_id": "B999"}))
        assert response.status_code == 409

    def test_13_failed_invoice_creates_nothing_and_leaves_no_gap(self, client, session, issuer):
        """A failure after creating the company rolls everything back, numbering included."""
        product = make_product(session)
        bad = payload(product, new_company={**NEW_COMPANY, "tax_id": "B1"}, lines=[line(product, product_id=str(uuid.uuid4()))])
        assert client.post("/api/invoices", json=bad).status_code == 422
        assert session.scalar(select(func.count()).select_from(m.Company)) == 0
        ok = client.post("/api/invoices", json=payload(product)).json()
        assert ok["invoice_number"].endswith("-0001")

    def test_14_missing_issuer_data_is_503(self, client, session, monkeypatch):
        """Without the seller's data no invoice can be issued (whatever .env contains)."""
        from el_setero_manolo_app.config import settings
        monkeypatch.setitem(settings.issuer.as_dict(), "name", "")
        product = make_product(session)
        assert client.post("/api/invoices", json=payload(product)).status_code == 503

    def test_15_requires_authentication(self, anonymous_client):
        """No token, no invoice."""
        assert anonymous_client.post("/api/invoices", json={}).status_code == 401

    def test_16_preview_matches_the_saved_totals(self, client, session, issuer):
        """The preview endpoint (quantity and price only) returns the amounts that will be saved."""
        product = make_product(session)
        preview = client.post("/api/invoices/preview", json={
            "invoice_type": "VDA", "reagp": True, "lines": [{"quantity": "10", "unit_price": "20"}]}).json()
        saved = client.post("/api/invoices", json=payload(product)).json()["totals"]
        assert preview == saved
        assert preview["line_amounts"] == ["200.00"]

    def test_17_preview_uses_the_vat_of_the_series(self, client):
        """Without a series the default VAT applies; a series with VAT 0 (VDA) adds none."""
        lines = [{"quantity": "10", "unit_price": "20"}]
        default = client.post("/api/invoices/preview", json={"lines": lines}).json()
        vda = client.post("/api/invoices/preview", json={"invoice_type": "VDA", "lines": lines}).json()
        assert (default["vat_amount"], default["total"]) == ("20.00", "220.00")
        assert (vda["vat_amount"], vda["total"]) == ("0.00", "200.00")

    def test_18_new_company_is_a_customer_by_default(self, client, session, issuer):
        """Role and customer status are not sent from the invoice form: the company is created as a customer."""
        product = make_product(session)
        body = client.post("/api/invoices", json=payload(product)).json()
        company = session.get(m.Company, uuid.UUID(body["company_id"]))
        assert company.roles == ["Cliente"]
        assert company.customer_status == "Cliente"

    def test_19_billing_address_defaults_to_the_address(self, client, session, issuer):
        """Without a billing address the normal address is printed; a different one is kept as given."""
        product = make_product(session)
        company = {k: v for k, v in NEW_COMPANY.items() if k != "billing_address"}
        same = client.post("/api/invoices", json=payload(product, new_company={**company, "address": "Plaza 3, Jerez"}))
        assert same.json()["customer_address"] == "Plaza 3, Jerez"
        other = {**company, "tax_id": "B2", "address": "Plaza 3, Jerez", "billing_address": "Calle Fiscal 9"}
        different = client.post("/api/invoices", json=payload(product, new_company=other))
        assert different.json()["customer_address"] == "Calle Fiscal 9"


REAGP = {"reagp": True}


class TestReagpReceipt:
    """Tests for REAGP receipts (Recibo Recolector REAGP) and the VDA ticket to individuals."""

    def test_0_company_buyer_adds_compensation_and_withholds_irpf(self, client, session, issuer):
        """4000 kg at 0.50: base 2000, compensation 12 % = 240, IRPF 2 % of 2240 = 44.80, total 2195.20."""
        product = make_product(session)
        body = client.post("/api/invoices", json=payload(
            product, **REAGP, lines=[line(product, quantity="4000", unit_price="0.50")],
        )).json()
        assert body["buyer_type"] == "empresa"
        assert body["invoice_number"] == "A-0001"  # the company's own series
        totals = body["totals"]
        assert (totals["taxable_base"], totals["compensation_amount"], totals["withholding_amount"], totals["total"]) == (
            "2000.00", "240.00", "44.80", "2195.20")
        assert totals["vat_amount"] == "0.00"

    def test_1_plain_vda_receipt_is_always_a_ticket(self, client, session, issuer):
        """A plain VDA receipt to a company is refused: it is issued as a ticket and gets the data with REAGP."""
        product = make_product(session)
        response = client.post("/api/invoices", json=payload(product, reagp=False))
        assert response.status_code == 422
        assert "particular" in response.text

    def test_2_preview_matches_the_saved_reagp_totals(self, client, session, issuer):
        """The preview with reagp returns what is saved."""
        product = make_product(session)
        preview = client.post("/api/invoices/preview", json={
            "invoice_type": "VDA", "reagp": True, "lines": [{"quantity": "10", "unit_price": "20"}]}).json()
        saved = client.post("/api/invoices", json=payload(product, **REAGP)).json()["totals"]
        assert (preview["compensation_amount"], preview["withholding_amount"], preview["total"]) == ("24.00", "4.48", "219.52")
        for key in ("taxable_base", "compensation_amount", "withholding_amount", "total"):
            assert preview[key] == saved[key], key

    def test_3_reagp_only_for_vda(self, client, session, issuer):
        """A REAGP receipt in another series is rejected."""
        product = make_product(session)
        response = client.post("/api/invoices", json=payload(product, invoice_type="Agrario", reagp=True))
        assert response.status_code == 422

    def test_4_balance_view_uses_the_receipt_total(self, client, session, issuer):
        """invoice_balance totals a REAGP receipt like the API (base + compensation - withholding)."""
        product = make_product(session)
        body = client.post("/api/invoices", json=payload(
            product, **REAGP, lines=[line(product, quantity="4000", unit_price="0.50")],
        )).json()
        row = session.execute(text("SELECT * FROM invoice_balance WHERE invoice_id = :id"),
                              {"id": uuid.UUID(body["id"])}).mappings().one()
        assert float(row["total_amount"]) == 2195.20
        assert float(row["total_before_tax"]) == 2000.00

    def test_5_rates_are_a_copy(self, client, session, issuer, monkeypatch):
        """Changing the REAGP rates in settings does not alter a receipt already issued."""
        from el_setero_manolo_app.config import settings

        product = make_product(session)
        body = client.post("/api/invoices", json=payload(product, **REAGP)).json()
        monkeypatch.setitem(settings.invoicing.reagp.as_dict(), "compensation_rate", 0.5)
        again = client.get(f"/api/invoices/{body['id']}").json()
        assert again["totals"]["total"] == body["totals"]["total"]


    def test_6_each_company_has_its_own_series(self, client, session, issuer):
        """Every company is numbered apart, keeps its key, and the general VDA series is not affected."""
        product = make_product(session)
        first = billed_company(session)
        second = billed_company(session, "Bar Dos", tax_id="B22222222")
        year = date.today().year

        def issue(company, **extra):
            data = {"company_id": str(company.id), "lines": [line(product)], **REAGP, **extra}  # with traceability
            return client.post("/api/invoices", json=data).json()["invoice_number"]

        assert [issue(first), issue(second), issue(first)] == [
            "A-0001", "B-0001", "A-0002"]
        ticket = client.post("/api/invoices", json=ticket_request(product)).json()
        assert ticket["invoice_number"] == f"VDA{year}-0004"  # after 3 traceability documents

    def test_7_weight_unit_is_required(self, client, session, issuer):
        """A company receipt with a line not in kg is rejected."""
        product = make_product(session)
        boxes = client.post("/api/invoices", json=payload(product, traceability=True, lines=[line(product, unit="caja")]))
        assert boxes.status_code == 422

    def test_8_traceability_download_and_email_only_for_companies(
        self, client, session, issuer, email_enabled, sent_emails
    ):
        """A company receipt has a traceability PDF, emailed with it; an individual one has none."""
        product = make_product(session)
        company = client.post("/api/invoices", json=payload(product, traceability=True)).json()
        assert len(sent_emails[0]["attachments"]) == 2
        response = client.get(f"/api/invoices/{company['id']}/traceability")
        assert response.status_code == 200 and response.content.startswith(b"%PDF")
        other = client.post("/api/invoices", json=ticket_request(product)).json()
        assert len(sent_emails[1]["attachments"]) == 1
        assert client.get(f"/api/invoices/{other['id']}/traceability").status_code == 404


    def test_9_traceability_shares_the_general_vda_series(self, client, session, issuer):
        """A company receipt's traceability takes number 0001 of the VDA series, so the next individual one is 0002."""
        product = make_product(session)
        year = date.today().year
        company = client.post("/api/invoices", json=payload(product, traceability=True)).json()
        assert company["traceability_number"] == f"VDA{year}-0001"
        individual = client.post("/api/invoices", json=ticket_request(product)).json()
        assert individual["invoice_number"] == f"VDA{year}-0002"
        assert individual["traceability_number"] is None


    def test_10_company_receipt_needs_the_holder_address(self, client, session, issuer, monkeypatch):
        """Without ISSUER_HOME_ADDRESS a company receipt is refused; an individual one is still issued."""
        from el_setero_manolo_app.config import settings

        monkeypatch.setitem(settings.issuer.as_dict(), "home_address", "")
        product = make_product(session)
        assert client.post("/api/invoices", json=payload(product, **REAGP)).status_code == 503
        assert client.post("/api/invoices", json=ticket_request(product)).status_code == 201


    def test_11_company_series_does_not_restart_each_year(self, client, session, issuer):
        """The letter series keeps counting across years, so a receipt number is never repeated."""
        product = make_product(session)
        company = billed_company(session)
        numbers = [client.post("/api/invoices", json={
            "company_id": str(company.id), "lines": [line(product)], "issue_date": day, **REAGP,
        }).json()["invoice_number"] for day in ("2026-12-31", "2027-01-01")]
        assert numbers == ["A-0001", "A-0002"]


    def test_12_traceability_is_optional(self, client, session, issuer, email_enabled, sent_emails):
        """Without traceability: no document, no VDA number used, only the receipt emailed, any unit."""
        product = make_product(session)
        year = date.today().year
        body = client.post("/api/invoices", json=payload(
            product, **REAGP, traceability=False, lines=[line(product, unit="caja")])).json()
        assert body["invoice_number"] == "A-0001" and body["traceability_number"] is None
        assert len(sent_emails[0]["attachments"]) == 1
        assert client.get(f"/api/invoices/{body['id']}/traceability").status_code == 404
        individual = client.post("/api/invoices", json=ticket_request(product)).json()
        assert individual["invoice_number"] == f"VDA{year}-0001"


    def test_13_ticket_to_an_individual_has_no_company(self, client, session, issuer, email_enabled, sent_emails):
        """A ticket stores no company or customer data, is numbered in VDA and can be emailed."""
        product = make_product(session)
        response = client.post("/api/invoices", json={"buyer_type": "particular", "lines": [line(product)]})
        assert response.status_code == 201
        body = response.json()
        assert body["invoice_number"] == f"VDA{date.today().year}-0001"
        assert (body["company_id"], body["customer_name"], body["customer_tax_id"], body["customer_address"]) == (None,) * 4
        assert body["totals"]["total"] == "200.00"
        assert session.scalar(select(func.count()).select_from(m.Company)) == 0
        assert "particular" in sent_emails[0]["body"]

    def test_14_ticket_rejects_a_company_or_reagp(self, client, session, issuer):
        """An individual cannot carry company data nor get a REAGP receipt."""
        product = make_product(session)
        with_company = client.post("/api/invoices", json=payload(product, buyer_type="particular"))
        reagp = client.post("/api/invoices", json={"buyer_type": "particular", "reagp": True, "lines": [line(product)]})
        assert (with_company.status_code, reagp.status_code) == (422, 422)

    def test_15_final_price_is_what_the_customer_pays(self, client, session, issuer):
        """With a final price of 30 EUR/kg the receipt totals 30 x kilos and its order keeps the 30 agreed."""
        product = make_product(session)
        response = client.post("/api/invoices", json=payload(
            product, **REAGP, lines=[line(product, quantity="2.5", unit_price=None, final_unit_price="30")],
        ))
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["items"][0]["unit_price"] == "27.3324"
        assert body["totals"]["total"] == "75.00"
        order = client.get(f"/api/orders/{body['order_id']}").json()
        assert float(order["items"][0]["agreed_unit_price_after_tax"]) == 30

    def test_16_preview_with_final_price(self, client, session, issuer):
        """The preview works the base out of the final price too."""
        totals = client.post("/api/invoices/preview", json={
            "invoice_type": "VDA", "reagp": True, "lines": [{"quantity": "1", "final_unit_price": "30"}]}).json()
        assert (totals["taxable_base"], totals["total"]) == ("27.33", "30.00")

    def test_17_line_needs_a_price(self, client, session, issuer):
        """A line without base nor final price is refused."""
        product = make_product(session)
        response = client.post("/api/invoices", json=payload(product, lines=[line(product, unit_price=None)]))
        assert response.status_code == 422


def truffle_request(company, product, **overrides):
    """Return a valid request of a truffle invoice (series "Trufa") to an existing company."""
    return {"invoice_type": "Trufa", "company_id": str(company.id), "lines": [line(product)], **overrides}


class TestTruffleInvoice:
    """Tests for the truffle invoices: issued by the SL, 4 % VAT, numbered L-26-0001."""

    def test_0_has_four_percent_vat(self, client, session, issuer):
        """10 kg at 20 EUR: base 200, VAT 8, total 208, no REAGP amounts."""
        product, company = make_product(session), billed_company(session)
        response = client.post("/api/invoices", json=truffle_request(company, product))
        assert response.status_code == 201, response.text
        totals = response.json()["totals"]
        assert (totals["taxable_base"], totals["vat_amount"], totals["total"]) == ("200.00", "8.00", "208.00")
        assert float(totals["vat_rate"]) == 0.04 and totals["compensation_amount"] == "0.00"

    def test_1_numbered_in_the_l_series_with_short_year(self, client, session, issuer):
        """Truffle invoices are L-26-0001, L-26-0002..., apart from the VDA series."""
        product, company = make_product(session), billed_company(session)
        numbers = [client.post("/api/invoices", json=truffle_request(company, product)).json()["invoice_number"]
                   for _ in range(2)]
        assert numbers == [f"L-{date.today():%y}-0001", f"L-{date.today():%y}-0002"]
        ticket = client.post("/api/invoices", json=ticket_request(product)).json()
        assert ticket["invoice_number"] == f"VDA{date.today().year}-0001"

    def test_2_sequence_restarts_each_year(self, client, session, issuer):
        """The first invoice of another year is number 1 of that year."""
        product, company = make_product(session), billed_company(session)
        first = client.post("/api/invoices", json=truffle_request(company, product, issue_date="2026-12-30")).json()
        second = client.post("/api/invoices", json=truffle_request(company, product, issue_date="2027-01-02")).json()
        assert (first["invoice_number"], second["invoice_number"]) == ("L-26-0001", "L-27-0001")

    def test_3_only_to_a_company_and_never_reagp(self, client, session, issuer):
        """A truffle invoice to an individual or as a REAGP receipt is refused."""
        product, company = make_product(session), billed_company(session)
        individual = {"invoice_type": "Trufa", "buyer_type": "particular", "lines": [line(product)]}
        assert client.post("/api/invoices", json=individual).status_code == 422
        assert client.post("/api/invoices", json=truffle_request(company, product, reagp=True)).status_code == 422

    def test_4_pdf_prints_the_sl_as_issuer(self, client, session, issuer, monkeypatch):
        """The PDF is built with the SL's data, not the holder's."""
        from el_setero_manolo_app.crm.services import invoice_pdf

        printed = []
        original = invoice_pdf._own_issuer_block

        def spy(own, *args):
            printed.append(own.as_dict())
            return original(own, *args)

        monkeypatch.setattr(invoice_pdf, "_own_issuer_block", spy)
        product, company = make_product(session), billed_company(session)
        body = client.post("/api/invoices", json=truffle_request(company, product)).json()
        response = client.get(f"/api/invoices/{body['id']}/pdf")
        assert response.status_code == 200 and response.content.startswith(b"%PDF")
        assert printed and printed[0]["name"] == "CABALLERO TRUFERO SL" and printed[0]["registry"] == "21.031253/HU"

    def test_5_missing_sl_data_is_503(self, client, session, issuer, monkeypatch):
        """Without the SL's name no truffle invoice is issued, even with the holder's data set."""
        from el_setero_manolo_app.config import settings
        monkeypatch.setitem(settings.invoicing.issuers.Trufa.as_dict(), "name", "")
        product, company = make_product(session), billed_company(session)
        assert client.post("/api/invoices", json=truffle_request(company, product)).status_code == 503

    def test_6_rectified_in_its_own_series(self, client, session, issuer):
        """A truffle invoice is rectified as LR-0001, keeping its 4 % VAT."""
        product, company = make_product(session), billed_company(session)
        body = client.post("/api/invoices", json=truffle_request(company, product)).json()
        response = client.post(f"/api/invoices/{body['id']}/rectify", json={
            "reason": "Precio mal puesto", "lines": [line(product, unit_price="25")]})
        assert response.status_code == 201, response.text
        rectifying = response.json()
        assert rectifying["invoice_number"] == "LR-0001" and rectifying["invoice_type"] == "Trufa"
        assert float(rectifying["totals"]["vat_rate"]) == 0.04

    def test_7_companies_never_get_the_letter_l(self, client, session, issuer):
        """The company after the one with K gets M: L belongs to the truffle series."""
        product = make_product(session)
        billed_company(session, "Con la K", tax_id="B11111111", receipt_series=11)
        company = billed_company(session, "Siguiente", tax_id="B22222222")
        number = client.post("/api/invoices", json=company_request(company, product)).json()["invoice_number"]
        assert number == "M-0001"


class TestInvoiceEmail:
    """Tests for the emailing of invoices."""

    def issue(self, client, session):
        """Issue an invoice for a company with billing data and return the response body."""
        company = billed_company(session)
        product = make_product(session)
        return client.post("/api/invoices", json=company_request(company, product)).json()

    def test_0_email_disabled_leaves_pending(self, client, session, issuer, sent_emails):
        """With email.enabled = false the invoice is saved as pending and nothing is sent."""
        body = self.issue(client, session)
        assert body["email_status"] == "pending"
        assert sent_emails == []

    def test_1_sent_to_configured_address_with_pdf(self, client, session, issuer, email_enabled, sent_emails):
        """The PDF goes to the configured address and the result is recorded."""
        body = self.issue(client, session)
        assert body["email_status"] == "sent"
        assert body["email_recipient"] == "facturas@example.com"
        assert body["email_sent_at"] and body["email_error"] is None
        (mail,) = sent_emails
        assert mail["recipient"] == "facturas@example.com"
        assert body["invoice_number"] in mail["subject"]
        filename, content, mime = mail["attachments"][0]
        assert filename == f"{body['invoice_number']}.pdf" and content.startswith(b"%PDF") and mime == "application/pdf"

    def test_2_failure_keeps_the_invoice_and_can_be_retried(self, client, session, issuer, email_enabled, monkeypatch):
        """If the mail fails the invoice exists with status failed; resending later succeeds."""
        def boom(**kwargs):
            raise EmailError("servidor caído")

        monkeypatch.setattr(invoices_service, "send_email", boom)
        body = self.issue(client, session)
        assert body["email_status"] == "failed" and "servidor caído" in body["email_error"]
        assert client.get(f"/api/invoices/{body['id']}").status_code == 200

        sent = []
        monkeypatch.setattr(invoices_service, "send_email", lambda **kwargs: sent.append(kwargs))
        retry = client.post(f"/api/invoices/{body['id']}/send").json()
        assert retry["email_status"] == "sent" and retry["email_error"] is None and len(sent) == 1

    def test_3_cannot_send_twice(self, client, session, issuer, email_enabled, sent_emails):
        """Resending an invoice that was already sent is a conflict."""
        body = self.issue(client, session)
        assert client.post(f"/api/invoices/{body['id']}/send").status_code == 409
        assert len(sent_emails) == 1

    def test_4_missing_recipient_marks_failed(self, client, session, issuer, monkeypatch, sent_emails):
        """Enabled email without a configured destination fails clearly instead of sending."""
        from el_setero_manolo_app.config import settings
        monkeypatch.setitem(settings.email.as_dict(), "enabled", True)
        monkeypatch.setitem(settings.email.as_dict(), "invoice_recipient", "")
        body = self.issue(client, session)
        assert body["email_status"] == "failed" and "EMAIL_INVOICE_RECIPIENT" in body["email_error"]


class TestReadInvoices:
    """Tests for listing, reading and downloading invoices."""

    def test_0_list_filters_and_search(self, client, session, issuer):
        """Invoices can be searched by number or customer and filtered by email status."""
        product = make_product(session)
        a = billed_company(session, "A", billing_name="Pedro Pérez")
        b = billed_company(session, "B", billing_name="María López", tax_id="Y7654321M")
        for company in (a, b):
            client.post("/api/invoices", json=company_request(company, product))
        assert client.get("/api/invoices").json()["total"] == 2
        assert client.get("/api/invoices", params={"search": "lópez"}).json()["total"] == 1
        assert client.get("/api/invoices", params={"email_status": "failed"}).json()["total"] == 0

    def test_1_pdf_download(self, client, session, issuer):
        """The PDF endpoint returns the file named after the invoice number."""
        company = billed_company(session)
        product = make_product(session)
        body = client.post("/api/invoices", json=company_request(company, product)).json()
        response = client.get(f"/api/invoices/{body['id']}/pdf")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert body["invoice_number"] in response.headers["content-disposition"]
        assert response.content.startswith(b"%PDF")

    def test_2_unknown_invoice_is_404(self, client):
        """Unknown ids answer 404."""
        assert client.get(f"/api/invoices/{uuid.uuid4()}").status_code == 404

    def test_3_products_endpoint(self, client, session):
        """The products list feeds the invoice form (active products only by default)."""
        make_product(session, "Activo")
        make_product(session, "Inactivo", is_active=False)
        assert [p["name"] for p in client.get("/api/products").json()] == ["Activo"]
        assert len(client.get("/api/products", params={"active_only": False}).json()) == 2


class TestInvoiceFromOrder:
    """Tests for POST /api/invoices with an existing order."""

    def test_0_the_order_is_reused(self, client, session, issuer):
        """The invoice links to the order, which gets the agreed price and no copy is created."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        response = client.post("/api/invoices", json=ticket_request(product, order_id=str(order.id)))
        assert response.status_code == 201, response.text
        orders = client.get("/api/orders").json()["items"]
        assert [o["id"] for o in orders] == [str(order.id)]
        assert orders[0]["invoices"][0]["id"] == response.json()["id"]
        assert float(orders[0]["items"][0]["agreed_unit_price_after_tax"]) == 20

    def test_1_an_order_is_invoiced_only_once(self, client, session, issuer):
        """A second invoice for the same order is refused."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        data = ticket_request(product, order_id=str(order.id))
        assert client.post("/api/invoices", json=data).status_code == 201
        assert client.post("/api/invoices", json=data).status_code == 409

    def test_2_other_customer_is_refused(self, client, session, issuer):
        """The order of one company cannot be invoiced to another; a ticket to an individual is allowed."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        other = payload(product, order_id=str(order.id))
        assert client.post("/api/invoices", json=other).status_code in (400, 422)
        ticket = client.post("/api/invoices", json=ticket_request(product, order_id=str(order.id)))
        assert ticket.status_code == 201, ticket.text
        assert ticket.json()["company_id"] is None

    def test_3_voiding_the_invoice_cancels_the_order(self, client, session, issuer):
        """An order that existed before the invoice is kept but cancelled with its voiding."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        invoice = client.post("/api/invoices", json=ticket_request(product, order_id=str(order.id))).json()
        assert client.post(f"/api/invoices/{invoice['id']}/void", json={"reason": "Error"}).status_code == 200
        orders = client.get("/api/orders").json()["items"]
        assert [o["id"] for o in orders] == [str(order.id)]
        assert orders[0]["status"] == "Cancelado"

    def test_4_agreed_price_is_binding(self, client, session, issuer):
        """A line of an order with an agreed price cannot be invoiced at another price."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        item = order.items[0]
        item.agreed_unit_price_after_tax = 15
        session.commit()
        data = ticket_request(product, order_id=str(order.id), lines=[line(product, order_item_id=str(item.id))])
        assert client.post("/api/invoices", json=data).status_code in (400, 422)
        data["lines"] = [line(product, order_item_id=str(item.id), unit_price="15")]
        assert client.post("/api/invoices", json=data).status_code == 201

    def test_5_each_line_prices_its_order_line(self, client, session, issuer):
        """With two lines of one product, each order line gets the price of its own invoice line."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        order.items.append(m.OrderItem(product_id=product.id, quantity=2, unit="kg"))
        session.commit()
        first, second = (str(i.id) for i in order.items)
        data = ticket_request(product, order_id=str(order.id), lines=[
            line(product, order_item_id=second, unit_price="12"), line(product, order_item_id=first, unit_price="18")])
        assert client.post("/api/invoices", json=data).status_code == 201
        items = client.get("/api/orders").json()["items"][0]["items"]
        prices = {i["id"]: float(i["agreed_unit_price_after_tax"]) for i in items}
        assert prices == {first: 18, second: 12}

    def test_6_order_edit_sets_and_keeps_the_price(self, client, session):
        """Editing an order sets the agreed price, and leaves it alone when it is not sent."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        sent = {"id": str(order.items[0].id), "product_id": str(product.id), "quantity": "5"}
        for item in ({**sent, "agreed_unit_price_after_tax": "9.5"}, sent):
            response = client.patch(f"/api/orders/{order.id}", json={"items": [item]})
            assert response.status_code == 200, response.text
            assert float(response.json()["items"][0]["agreed_unit_price_after_tax"]) == 9.5

    def test_7_agreed_price_is_the_final_price_of_a_reagp_receipt(self, client, session, issuer):
        """An order agreed at 30 EUR/kg gives a REAGP receipt the customer pays 30 x kilos for."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        item = order.items[0]
        item.agreed_unit_price_after_tax = 30
        session.commit()
        data = payload(product, **REAGP, new_company=None, company_id=str(company.id), order_id=str(order.id),
                       lines=[line(product, order_item_id=str(item.id), unit_price=None, final_unit_price="30")])
        response = client.post("/api/invoices", json=data)
        assert response.status_code == 201, response.text
        assert response.json()["totals"]["total"] == "300.00"

    def test_9_truffle_orders_are_agreed_without_vat(self, client, session, issuer):
        """An order agreed at 1060 EUR/kg is invoiced at 1060 plus 4 % VAT; the VAT is not taken off the price."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product, quantity="0.106")
        item = order.items[0]
        item.agreed_unit_price_after_tax = 1060
        session.commit()
        data = {"invoice_type": "Trufa", "buyer_type": "empresa", "company_id": str(company.id), "order_id": str(order.id)}
        sent = line(product, order_item_id=str(item.id), quantity="0.106", unit_price="1019.2308")
        assert client.post("/api/invoices", json={**data, "lines": [sent]}).status_code == 422
        response = client.post("/api/invoices", json={**data, "lines": [{**sent, "unit_price": "1060"}]})
        assert response.status_code == 201, response.text
        totals = response.json()["totals"]
        assert (totals["taxable_base"], totals["vat_amount"], totals["total"]) == ("112.36", "4.49", "116.85")

    def test_10_order_of_a_direct_truffle_invoice(self, client, session, issuer):
        """The order created with a truffle invoice keeps the price without VAT too."""
        product, company = make_product(session), billed_company(session)
        client.post("/api/invoices", json={
            "invoice_type": "Trufa", "buyer_type": "empresa", "company_id": str(company.id), "lines": [line(product, unit_price="20")]})
        order = client.get("/api/orders").json()["items"][0]
        assert float(order["items"][0]["agreed_unit_price_after_tax"]) == 20
        assert client.get("/api/invoices/config").json()["base_price_types"] == ["Trufa"]

    def test_8_reagp_base_price_must_match_the_agreed_final_price(self, client, session, issuer):
        """Sending the agreed 30 as the base of a REAGP receipt would charge more: it is refused."""
        product, company = make_product(session), billed_company(session)
        order = make_order(session, company, product)
        item = order.items[0]
        item.agreed_unit_price_after_tax = 30
        session.commit()
        data = payload(product, **REAGP, new_company=None, company_id=str(company.id), order_id=str(order.id),
                       lines=[line(product, order_item_id=str(item.id), unit_price="30")])
        assert client.post("/api/invoices", json=data).status_code in (400, 422)


class TestEmailStatus:
    """Tests for PUT /api/invoices/{id}/email-status."""

    def test_0_marked_by_hand_without_emailing(self, client, session, issuer, sent_emails):
        """An invoice goes to sent and back to pending, and no email leaves."""
        invoice = issue_invoice(client, make_product(session))
        url = f"/api/invoices/{invoice['id']}/email-status"
        sent = client.put(url, json={"sent": True}).json()
        assert sent["email_status"] == "sent" and sent["email_sent_at"]
        pending = client.put(url, json={"sent": False}).json()
        assert pending["email_status"] == "pending" and pending["email_sent_at"] is None
        assert sent_emails == []
