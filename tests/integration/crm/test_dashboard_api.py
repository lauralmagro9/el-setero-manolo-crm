"""Tests for the dashboard endpoint."""

from datetime import date, datetime, timedelta

from el_setero_manolo_app.crm.services.dashboard import get_sales_summary

from tests.utils.factories import make_company, make_contact, make_interaction, make_lot, make_order, make_product
from tests.utils.invoice_api import issue_invoice


# A Wednesday: its week starts on Monday the 16th
TODAY = date(2026, 11, 18)


def add_order(session, company, product, delivered_on, status="Entregado", price="10"):
    """Insert an order of 5 kg delivered on `delivered_on`, at `price` per kg."""
    order = make_order(session, company, product, status=status, requested_delivery_date=delivered_on)
    order.items[0].agreed_unit_price_after_tax = price
    session.commit()
    return order


class TestDashboard:
    """Tests for /api/dashboard."""

    def test_0_empty_database(self, client):
        """With no data every counter is zero and every status is listed."""
        body = client.get("/api/dashboard").json()
        assert body["pending_interactions"] == 0
        assert body["recent_interactions"] == []
        assert len(body["customers_by_status"]) == 7
        assert all(row["count"] == 0 for row in body["customers_by_status"])

    def test_1_customers_by_status(self, client, session):
        """Companies and private customers are counted by customer status (a company's contacts are not)."""
        make_company(session, "A", customer_status="Interesado")
        b = make_company(session, "B", customer_status="Cliente")
        make_contact(session, b)
        client.post("/api/contacts", json={"first_name": "Lola", "customer_status": "Interesado"})
        counts = {r["customer_status"]: r["count"] for r in client.get("/api/dashboard").json()["customers_by_status"]}
        assert counts["Interesado"] == 2
        assert counts["Cliente"] == 1
        assert counts["Perdido"] == 0

    def test_2_interaction_windows_and_pending(self, client, session):
        """Interactions are counted per window; pending and unassigned notes are reported."""
        company = make_company(session)
        make_interaction(session, company, occurred_at=datetime.now() - timedelta(days=2))
        make_interaction(session, company, occurred_at=datetime.now() - timedelta(days=20))
        make_interaction(session, company, occurred_at=datetime.now() - timedelta(days=60))
        make_interaction(session, None, source="nota_de_voz", summary=None, transcript="x",
                         processing_status="pendiente")
        body = client.get("/api/dashboard").json()
        assert body["interactions_short_window"] == 2  # 2 days ago + the voice note (now)
        assert body["interactions_long_window"] == 3
        assert body["pending_interactions"] == 1
        assert body["unassigned_voice_notes"] == 1
        assert len(body["recent_interactions"]) == 4

    def test_3_lot_alerts(self, client, session):
        """Lots about to expire and lots running out appear in their own lists."""
        make_lot(session, "Caduca pronto", quantity="10", expires_in_days=3)
        make_lot(session, "Casi agotado", quantity="1")
        make_lot(session, "Sobrado", quantity="50", expires_in_days=200)
        body = client.get("/api/dashboard").json()
        assert [x["product_name"] for x in body["expiring_lots"]] == ["Caduca pronto"]
        assert [x["product_name"] for x in body["low_stock_lots"]] == ["Casi agotado"]


class TestSalesSummary:
    """Tests for the sales overview (get_sales_summary and /api/dashboard/sales)."""

    def test_0_week_and_month_add_the_documents(self, client, session, issuer):
        """Only documents that count, dated inside each period, add up (base + REAGP compensation)."""
        product = make_product(session)
        for day in (date(2026, 11, 16), date(2026, 11, 3), date(2026, 10, 31)):
            issue_invoice(client, product, operation_date=day.isoformat())
        voided = issue_invoice(client, product, operation_date="2026-11-17")
        client.post(f"/api/invoices/{voided['id']}/void", json={"reason": "Error"})
        summary = get_sales_summary(session, today=TODAY)
        assert (summary.week.start, summary.week.total, summary.week.documents) == (date(2026, 11, 16), 200, 1)
        assert (summary.month.start, summary.month.total, summary.month.documents) == (date(2026, 11, 1), 400, 2)

    def test_1_delivered_orders_without_document_are_reported(self, session):
        """A delivered order without document adds nothing to the sales and is counted apart."""
        company, product = make_company(session), make_product(session)
        add_order(session, company, product, TODAY)
        week = get_sales_summary(session, today=TODAY).week
        assert (week.total, week.documents, week.undocumented_orders) == (0, 0, 1)

    def test_2_undelivered_orders(self, session):
        """Orders neither delivered nor cancelled are waiting to be delivered."""
        company, product = make_company(session), make_product(session)
        for status in ("Nuevo", "Confirmado", "Entregado", "Cancelado"):
            add_order(session, company, product, TODAY, status=status)
        summary = get_sales_summary(session, today=TODAY)
        assert (summary.undelivered_orders, summary.undelivered_total) == (2, 100)

    def test_3_outstanding_until_paid(self, client, session, issuer):
        """An unpaid invoice is outstanding until it is marked as paid."""
        invoice = issue_invoice(client, make_product(session))
        body = client.get("/api/dashboard/sales").json()
        assert (body["outstanding_invoices"], float(body["outstanding_total"])) == (1, 200)
        client.put(f"/api/invoices/{invoice['id']}/payment", json={"paid": True})
        body = client.get("/api/dashboard/sales").json()
        assert (body["outstanding_invoices"], float(body["outstanding_total"])) == (0, 0)
