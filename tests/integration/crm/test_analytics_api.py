"""Tests for GET /api/dashboard/analytics."""

from datetime import date, datetime

from el_setero_manolo_app import models as m

from tests.utils.factories import make_company, make_lot, make_product
from tests.utils.invoice_api import BILLING, convert, issue_company_document, issue_invoice, kg_line
from tests.utils.seed import seed_order_with_lot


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
        assert (body["revenue"], body["documents"], body["avg_price_per_kg"]) == ("0", 0, None)
        assert len(body["funnel"]) == 7 and body["conversion_rate"] is None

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
        assert (body["revenue"], body["documents"], body["kilos"]) == ("354.08", 2, "15.000")
        assert [(r["month"], r["revenue"]) for r in body["by_month"]] == [("2026-10", "150.00"), ("2026-11", "204.08")]
        assert [(c["name"], c["share"]) for c in body["top_customers"]] == [("Juan Autónomo", "0.5764"), ("Particulares", "0.4236")]
        assert {g["label"] for g in body["by_customer_type"]} == {"restaurante", "particular"}
        assert body["avg_price_per_kg"] == "22.15"  # bases (182.21 + 150) / 15 kg

    def test_2_margin_uses_the_lot_cost(self, client, session, issuer):
        """A line of an order served from a lot gets the lot cost and the margin."""
        product, lot, order, item = seed_order_with_lot(session)  # lot at 21 EUR/kg
        session.add(m.LotAllocation(lot_id=lot.id, order_item_id=item.id, quantity=3, status="consumida",
                                    allocated_at=datetime(2026, 11, 10)))
        company = session.get(m.Company, order.company_id)
        company.billing_name, company.tax_id, company.billing_address = "Juan", "B1", "Calle 1"
        session.commit()
        issue_company_document(client, session, product, company,
                      order_id=str(order.id), operation_date="2026-11-10",
                      lines=[{**kg_line(product, "3", "40"), "order_item_id": str(item.id)}])
        row = analytics(client)["by_product"][0]
        assert (row["base"], row["cost"], row["margin"]) == ("120.00", "63.00", "0.4750")  # (120 - 63) / 120

    def test_3_waste_by_reason(self, client, session):
        """Written-off stock is grouped by reason and valued at the lot cost."""
        lot = make_lot(session, "Mermado")
        session.add(m.LotAdjustment(lot_id=lot.id, quantity=2, reason="merma", adjusted_at=datetime(2026, 11, 2)))
        session.commit()
        waste = analytics(client)["waste"]
        assert [(w["reason"], w["quantity"]) for w in waste] == [("merma", "2.000")]

    def test_4_funnel_and_conversion(self, client, session):
        """Companies that moved in the period are counted per status; one of two became a customer."""
        won = client.post("/api/companies", json={"name": "A", "roles": ["Cliente"], "type": ["restaurante"],
                                                  "address": "Calle 1, Cádiz", "customer_status": "Contactado"}).json()
        client.post("/api/companies", json={"name": "B", "roles": ["Cliente"], "type": ["restaurante"],
                                            "address": "Calle 2, Cádiz", "customer_status": "Contactado"})
        client.put(f"/api/companies/{won['id']}/customer-status", json={"customer_status": "Cliente"})
        today = date.today().isoformat()
        body = analytics(client, start=today, end=today)
        steps = {f["status"]: f["count"] for f in body["funnel"]}
        assert (steps["Contactado"], steps["Cliente"]) == (2, 1)
        assert body["conversion_rate"] == "0.5000"
        assert body["avg_days_to_customer"] is not None

    def test_5_days_to_pay(self, client, session, issuer):
        """A paid document gives the days from issue to payment."""
        body = issue_invoice(client, make_product(session), issue_date="2026-11-01", operation_date="2026-11-01")
        client.put(f"/api/invoices/{body['id']}/payment", json={"paid": True, "paid_at": "2026-11-11T10:00:00"})
        assert analytics(client)["avg_days_to_pay"] == "10.0"
