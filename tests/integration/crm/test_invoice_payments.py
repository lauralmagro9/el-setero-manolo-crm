"""Tests for due dates, partial payments, the collections report and the overdue payment alerts."""

from datetime import date, timedelta

from sqlalchemy import select

from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services.agents.stock_agent import run_stock_agent

from tests.utils.factories import make_company, make_contact, make_product
from tests.utils.invoice_api import BILLING, issue_company_document, issue_invoice


def company_receipt(client, session, terms=None, issue_date=None):
    """Issue a 200 EUR document to a company (with `terms` days to pay); return its body."""
    company = make_company(session, f"Bar {terms}", payment_terms_days=terms, **{**BILLING, "tax_id": f"B{terms}"})
    extra = {"issue_date": issue_date.isoformat()} if issue_date else {}
    return issue_company_document(client, session, make_product(session, f"Boletus {terms}"), company, **extra)


class TestDueDate:
    """Tests for the due date given when issuing."""

    def test_0_company_terms_or_the_default(self, client, session, issuer):
        """A company pays in its own days, or in the default 30; an individual on delivery."""
        own = company_receipt(client, session, terms=15)
        default = company_receipt(client, session)
        individual = issue_invoice(client, make_product(session))
        issued = date.fromisoformat(own["issue_date"])
        assert own["due_date"] == (issued + timedelta(days=15)).isoformat()
        assert default["due_date"] == (issued + timedelta(days=30)).isoformat()
        assert individual["due_date"] == individual["issue_date"]

    def test_1_past_due_date_shows_as_overdue(self, client, session, issuer):
        """A document unpaid after its due date is "vencida"."""
        body = company_receipt(client, session, terms=10, issue_date=date.today() - timedelta(days=40))
        assert body["balance_status"] == "vencida"


class TestPayments:
    """Tests for POST/DELETE /api/invoices/{id}/payments and PUT .../payment."""

    def test_0_partial_payments_add_up(self, client, session, issuer):
        """Two partial payments leave the document paid, each with its method."""
        body = issue_invoice(client, make_product(session))
        url = f"/api/invoices/{body['id']}/payments"
        first = client.post(url, json={"amount": "50", "method": "bizum"}).json()
        assert (first["paid_amount"], first["outstanding_amount"], first["paid"]) == ("50.00", "150.00", False)
        last = client.post(url, json={"amount": "150", "method": "efectivo", "reference": "Caja"}).json()
        assert last["paid"] is True
        assert [(p["amount"], p["method"]) for p in last["payments"]] == [("50.0000", "bizum"), ("150.0000", "efectivo")]

    def test_1_cannot_pay_more_than_outstanding(self, client, session, issuer):
        """A payment above what is owed is refused."""
        body = issue_invoice(client, make_product(session))
        assert client.post(f"/api/invoices/{body['id']}/payments", json={"amount": "200.01"}).status_code == 422

    def test_2_payment_removed_by_mistake(self, client, session, issuer):
        """Deleting a payment makes its amount outstanding again."""
        body = issue_invoice(client, make_product(session))
        paid = client.post(f"/api/invoices/{body['id']}/payments", json={"amount": "200"}).json()
        after = client.delete(f"/api/invoices/{body['id']}/payments/{paid['payments'][0]['id']}").json()
        assert (after["paid"], after["outstanding_amount"]) == (False, "200.00")

    def test_3_mark_paid_with_method(self, client, session, issuer):
        """Marking as paid records the method given."""
        body = issue_invoice(client, make_product(session))
        client.put(f"/api/invoices/{body['id']}/payment", json={"paid": True, "method": "transferencia"})
        assert session.scalars(select(m.Payment.method)).all() == ["transferencia"]

    def test_4_voided_document_takes_no_payments(self, client, session, issuer):
        """Only documents that still count can be collected."""
        body = issue_invoice(client, make_product(session))
        client.post(f"/api/invoices/{body['id']}/void", json={"reason": "Error"})
        assert client.post(f"/api/invoices/{body['id']}/payments", json={"amount": "10"}).status_code == 409

    def test_5_method_can_be_corrected(self, client, session, issuer):
        """Marking as paid keeps the method, which can be changed later without touching the amount."""
        body = issue_invoice(client, make_product(session))
        [payment] = client.put(f"/api/invoices/{body['id']}/payment", json={"paid": True, "method": "efectivo"}).json()["payments"]
        assert payment["method"] == "efectivo"
        url = f"/api/invoices/{body['id']}/payments/{payment['id']}"
        changed = client.patch(url, json={"method": "bizum"}).json()
        assert changed["paid"] is True and changed["payments"][0]["method"] == "bizum"
        other = issue_invoice(client, make_product(session, "Otro"))
        assert client.patch(url.replace(body["id"], other["id"]), json={"method": "bizum"}).status_code == 404


class TestReceivables:
    """Tests for GET /api/invoices/receivables."""

    def test_0_grouped_by_days_overdue(self, client, session, issuer):
        """Each outstanding document falls in its group; paid or voided ones are left out."""
        today = date.today()
        company_receipt(client, session, terms=30)  # not due
        company_receipt(client, session, terms=0, issue_date=today - timedelta(days=10))  # 10 days late
        company_receipt(client, session, terms=1, issue_date=today - timedelta(days=91))  # 90 days late
        paid = issue_invoice(client, make_product(session))
        client.put(f"/api/invoices/{paid['id']}/payment", json={"paid": True})
        voided = issue_invoice(client, make_product(session, "Otro"))
        client.post(f"/api/invoices/{voided['id']}/void", json={"reason": "Error"})
        body = client.get("/api/invoices/receivables").json()
        assert [(b["label"], b["count"]) for b in body["buckets"]] == [
            ("Sin vencer", 1), ("1-30 días", 1), ("31-60 días", 0), ("Más de 60 días", 1)]
        assert (body["total"], body["overdue_total"]) == ("600.00", "400.00")
        assert [i["days_overdue"] for i in body["invoices"]] == [90, 10, 0]


class TestOverdueAlert:
    """Tests for the overdue payment alert raised by the daily agent."""

    def test_0_one_alert_per_overdue_document(self, client, session, issuer):
        """An overdue document raises one alert, not repeated on later runs; one not due raises none."""
        company_receipt(client, session, terms=0, issue_date=date.today() - timedelta(days=5))
        company_receipt(client, session, terms=30)
        run_stock_agent(session)
        run_stock_agent(session)
        alerts = session.scalars(select(m.Alert).where(m.Alert.type == "cobro_vencido")).all()
        assert len(alerts) == 1
        assert "200,00 €" in alerts[0].message and "5 días" in alerts[0].message


class TestInvoiceListFilters:
    """Tests for the payment, date and company filters of GET /api/invoices."""

    def test_0_payment_state_and_dates(self, client, session, issuer):
        """Paid, pending and overdue documents are told apart; both dates are included."""
        old = date.today() - timedelta(days=40)
        overdue = company_receipt(client, session, terms=10, issue_date=old)
        pending = company_receipt(client, session, terms=60)
        paid = company_receipt(client, session, terms=61)
        client.put(f"/api/invoices/{paid['id']}/payment", json={"paid": True})
        ids = lambda **p: {i["id"] for i in client.get("/api/invoices", params=p).json()["items"]}
        assert ids(payment="paid") == {paid["id"]}
        assert ids(payment="pending") == {overdue["id"], pending["id"]}
        assert ids(payment="overdue") == {overdue["id"]}
        assert ids(issued_to=old.isoformat()) == ids(issued_from=old.isoformat(), issued_to=old.isoformat()) == {overdue["id"]}
        assert client.get("/api/invoices", params={"payment": "x"}).status_code == 422

    def test_1_company_includes_the_receipts_of_its_people(self, client, session, issuer):
        """A receipt to an individual counts for the company of its contact, also in what it owes."""
        company, other = make_company(session, "Bar Sol"), make_company(session, "Bar Luna")
        contact = make_contact(session, company, "Ana")
        ticket = issue_invoice(client, make_product(session), contact_id=str(contact.id))
        issue_invoice(client, make_product(session, "Níscalo"))
        ids = lambda c: [i["id"] for i in client.get("/api/invoices", params={"company_id": str(c.id)}).json()["items"]]
        owed = lambda c: client.get("/api/invoices/receivables", params={"company_id": str(c.id)}).json()
        assert (ids(company), ids(other)) == ([ticket["id"]], [])
        assert (owed(company)["total"], len(owed(other)["invoices"])) == ("200.00", 0)
        assert owed(company)["invoices"][0]["contact"]["first_name"] == "Ana"
        assert len(client.get("/api/invoices/receivables").json()["invoices"]) == 2
