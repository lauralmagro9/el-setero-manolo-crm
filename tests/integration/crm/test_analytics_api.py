"""Tests for GET /api/dashboard/analytics."""

from datetime import date, datetime, timedelta

from sqlalchemy import update

from el_setero_manolo_app import models as m
from tests.utils.factories import make_company, make_contact, make_order, make_product
from tests.utils.invoice_api import (
    BILLING, convert, deliver, invoice_notes, issue_company_document, issue_invoice, kg_line, order_line,
)


def analytics(client, start="2026-01-01", end="2026-12-31"):
    """The analysis of the period, as returned by the API."""
    response = client.get("/api/dashboard/analytics", params={"start": start, "end": end})
    assert response.status_code == 200, response.text
    return response.json()


class TestAnalytics:
    """Tests for the analysis figures."""

    def test_0_empty_period(self, client):
        """Without documents everything is zero and the ratios are empty."""
        body = analytics(client)
        assert (body["revenue"], body["documents"], body["conversion_rate"]) == ("0", 0, None)
        assert body["kilos"] == {"sold": "0", "ordered": "0", "by_product": [], "by_customer": [], "by_product_customer": []}

    def test_1_revenue_counts_each_sale_once(self, client, session, issuer):
        """A converted document counts through its receipt (base + compensation); a voided one not at all.

        The receipt keeps the 200 the customer pays: base 182.21 + compensation 21.87 = 204.08 of revenue.
        """
        product = make_product(session)
        company = make_company(session, "Bar Sol", type=["restaurante"], **BILLING)
        document = issue_company_document(client, session, product, company, operation_date="2026-11-10")
        convert(client, document, operation_date="2026-11-10")
        issue_invoice(client, product, operation_date="2026-10-05",
                      lines=[kg_line(product, "5", "30")])  # individual: 150
        voided = issue_invoice(client, product, operation_date="2026-10-06")
        client.post(f"/api/invoices/{voided['id']}/void", json={"reason": "Error"})
        body = analytics(client)
        assert (body["revenue"], body["documents"], body["kilos"]["sold"]) == ("354.08", 2, "15.000")

    def test_2_conversion(self, client, session):
        """One of the two companies that moved in the period became a customer."""
        won = client.post("/api/companies", json={"name": "A", "roles": ["Cliente"], "type": ["restaurante"],
                                                  "address": "Calle 1, Cádiz", "customer_status": "Contactado"}).json()
        client.post("/api/companies", json={"name": "B", "roles": ["Cliente"], "type": ["restaurante"],
                                            "address": "Calle 2, Cádiz", "customer_status": "Contactado"})
        client.put(f"/api/companies/{won['id']}/customer-status", json={"customer_status": "Cliente"})
        today = date.today().isoformat()
        body = analytics(client, start=today, end=today)
        assert body["conversion_rate"] == "0.5000"
        assert body["avg_days_to_customer"] is not None

    def test_2b_not_contacted_yet_is_not_a_move(self, client, session):
        """A company on the radar does not lower the conversion, and its days count from the first contact."""
        new = {"roles": ["Cliente"], "type": ["restaurante"], "address": "Calle 1, Cádiz", "customer_status": "Por contactar"}
        won = client.post("/api/companies", json={**new, "name": "A"}).json()
        client.post("/api/companies", json={**new, "name": "B"})
        today = date.today().isoformat()
        assert analytics(client, start=today, end=today)["conversion_rate"] is None
        # On the radar for ten days before becoming a customer
        session.execute(update(m.StatusChange).values(changed_at=datetime.now() - timedelta(days=10)))
        session.commit()
        for status in ("Contactado", "Cliente"):
            client.put(f"/api/companies/{won['id']}/customer-status", json={"customer_status": status})
        body = analytics(client, start=today, end=today)
        assert (body["conversion_rate"], body["avg_days_to_customer"]) == ("1.0000", "0.0")

    def test_3_days_to_pay(self, client, session, issuer):
        """A paid document gives the days from issue to payment."""
        body = issue_invoice(client, make_product(session), issue_date="2026-11-01", operation_date="2026-11-01")
        client.put(f"/api/invoices/{body['id']}/payment", json={"paid": True, "paid_at": "2026-11-11T10:00:00"})
        assert analytics(client)["avg_days_to_pay"] == "10.0"


def kilos(client, group):
    """The rows of one group of kilos as (product, customer, sold, on order) with plain numbers."""
    return [(r["product"], r["customer"], float(r["sold"]), float(r["ordered"])) for r in analytics(client)["kilos"][group]]


class TestKilos:
    """Tests for the kilos sold and on order of the analysis."""

    def test_0_by_product_customer_and_both(self, client, session):
        """Delivered orders are sold, open ones on order and cancelled ones do not count."""
        boletus, trufa = make_product(session, "Boletus"), make_product(session, "Trufa")
        bar, meson = make_company(session, "Bar"), make_company(session, "Mesón")
        when = date(2026, 6, 1)
        make_order(session, bar, boletus, "5", "Entregado", requested_delivery_date=when)
        make_order(session, bar, boletus, "2", "Confirmado", requested_delivery_date=when)
        make_order(session, meson, boletus, "4", "Nuevo", requested_delivery_date=when)
        make_order(session, meson, trufa, "1", "Nuevo", requested_delivery_date=when)
        make_order(session, meson, trufa, "9", "Cancelado", requested_delivery_date=when)
        make_order(session, meson, trufa, "9", "Nuevo", requested_delivery_date=date(2027, 6, 1))  # another period
        assert kilos(client, "by_product") == [("Boletus", None, 5, 6), ("Trufa", None, 0, 1)]
        assert kilos(client, "by_customer") == [(None, "Bar", 5, 2), (None, "Mesón", 0, 5)]
        assert kilos(client, "by_product_customer") == [
            ("Boletus", "Bar", 5, 2), ("Boletus", "Mesón", 0, 4), ("Trufa", "Mesón", 0, 1)]

    def test_1_an_invoiced_order_counts_once(self, client, session, issuer):
        """The kilos of an order with an invoice are those of the invoice, even if it is not delivered yet."""
        product, company = make_product(session, "Trufa"), make_company(session, "Bar", **BILLING)
        order = make_order(session, company, product, "5", requested_delivery_date=date(2026, 6, 1))
        response = client.post("/api/invoices", json={
            "invoice_type": "Trufa", "company_id": str(company.id), "order_id": str(order.id),
            "operation_date": "2026-06-01", "lines": [order_line(order, product, "4")]})
        assert response.status_code == 201, response.text
        assert kilos(client, "by_customer") == [(None, "Bar", 4, 0)]

    def test_2_a_delivery_note_counts_once(self, client, session, issuer):
        """The kilos of a note are sold when handed over, and the same after invoicing it."""
        product, company = make_product(session, "Trufa"), make_company(session, "Bar", **BILLING)
        order = make_order(session, company, product, "5", requested_delivery_date=date(2026, 6, 1))
        note = deliver(client, company, product, order_id=str(order.id), delivery_date="2026-06-01",
                       lines=[order_line(order, product, "5")])
        assert kilos(client, "by_product") == [("Trufa", None, 5, 0)]
        assert invoice_notes(client, [note]).status_code == 201
        assert kilos(client, "by_product") == [("Trufa", None, 5, 0)]

    def test_3_individuals_by_contact(self, client, session, issuer):
        """A ticket counts for its contact, or under "Particulares" without one."""
        product = make_product(session, "Boletus")
        contact = make_contact(session, make_company(session), "Marta", last_name="Ruiz")
        issue_invoice(client, product, operation_date="2026-06-01", contact_id=str(contact.id))
        issue_invoice(client, product, operation_date="2026-06-01", lines=[kg_line(product, "3")])
        assert kilos(client, "by_customer") == [(None, "Marta Ruiz", 10, 0), (None, "Particulares", 3, 0)]

    def test_4_same_name_products_are_told_apart(self, client, session):
        """Two products called "Trufa" have a row each, with their species."""
        bar = make_company(session, "Bar")
        for species, quantity in (("Tuber melanosporum", "2"), ("Tuber aestivum", "1")):
            product = make_product(session, "Trufa", species=species)
            make_order(session, bar, product, quantity, requested_delivery_date=date(2026, 6, 1))
        assert kilos(client, "by_product") == [
            ("Trufa · Tuber melanosporum", None, 0, 2), ("Trufa · Tuber aestivum", None, 0, 1)]
