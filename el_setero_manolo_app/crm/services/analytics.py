"""Figures to take decisions: sales by month, customer and product, margins, waste, funnel and collection.

Everything is computed on the documents that still count as sales (issued; not voided, converted or
rectified), dated by their operation date. Revenue = taxable base + REAGP compensation.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from ... import enums as e
from ... import schemas as s
from ...config import settings

COUNTED = e.InvoiceStatus.ISSUED.value
CUSTOMER_REACHED = e.CustomerStatus.CUSTOMER.value

# Documents that count, inside the period (alias b = invoice_balance)
_COUNTED_IN_PERIOD = "b.stored_status = :counted AND b.operation_date BETWEEN :start AND :end"


def _ratio(part: Decimal | int | None, whole: Decimal | int | None) -> Decimal | None:
    """part / whole rounded to 4 decimals, or None when the whole is zero."""
    if not whole or part is None:
        return None
    return (Decimal(part) / Decimal(whole)).quantize(Decimal("0.0001"))


def _rows(session: Session, sql: str, **params):
    """Run `sql` with the period parameters and return its rows as mappings."""
    return session.execute(text(sql), params).mappings().all()


def _by_month(session: Session, params: dict) -> list[s.MonthRevenue]:
    """Revenue, documents and kilos of each month of the period."""
    rows = _rows(session, f"""
        SELECT to_char(b.operation_date, 'YYYY-MM') AS month,
               SUM(b.total_before_tax + b.compensation_amount) AS revenue, COUNT(*) AS documents,
               COALESCE(SUM((SELECT SUM(t.quantity) FROM invoice_item t WHERE t.invoice_id = b.invoice_id
                             AND t.deleted_at IS NULL AND lower(t.unit) = :unit)), 0) AS kilos
        FROM invoice_balance b WHERE {_COUNTED_IN_PERIOD}
        GROUP BY 1 ORDER BY 1
    """, **params)
    return [s.MonthRevenue(**r) for r in rows]


def _by_customer(session: Session, params: dict, total: Decimal) -> list[s.CustomerRevenue]:
    """Every customer of the period by revenue, with its share and how long it takes to pay."""
    rows = _rows(session, f"""
        SELECT b.company_id, COALESCE(MAX(b.customer_name), 'Particulares') AS name,
               SUM(b.total_before_tax + b.compensation_amount) AS revenue, COUNT(*) AS documents,
               AVG(CASE WHEN b.paid_amount >= b.total_amount AND b.total_amount > 0 THEN
                   (SELECT MAX(y.paid_at)::date FROM payment y WHERE y.invoice_id = b.invoice_id
                     AND y.deleted_at IS NULL) - b.issue_date END) AS avg_days_to_pay
        FROM invoice_balance b WHERE {_COUNTED_IN_PERIOD}
        GROUP BY b.company_id ORDER BY revenue DESC
    """, **params)
    return [
        s.CustomerRevenue(
            company_id=r["company_id"], name=r["name"], revenue=r["revenue"], documents=r["documents"],
            share=_ratio(r["revenue"], total) or Decimal("0"),
            avg_days_to_pay=None if r["avg_days_to_pay"] is None else Decimal(r["avg_days_to_pay"]).quantize(Decimal("0.1")),
        )
        for r in rows
    ]


def _by_customer_type(session: Session, params: dict) -> list[s.GroupRevenue]:
    """Revenue by type of business (its first type), with individuals apart."""
    rows = _rows(session, f"""
        SELECT COALESCE(c.type ->> 0, CASE WHEN b.company_id IS NULL THEN 'particular' ELSE 'sin tipo' END) AS label,
               SUM(b.total_before_tax + b.compensation_amount) AS revenue, COUNT(*) AS documents
        FROM invoice_balance b LEFT JOIN company c ON c.id = b.company_id
        WHERE {_COUNTED_IN_PERIOD}
        GROUP BY 1 ORDER BY revenue DESC
    """, **params)
    return [s.GroupRevenue(**r) for r in rows]


def _by_product(session: Session, params: dict) -> tuple[list[s.ProductRevenue], Decimal]:
    """Kilos, base and margin of each product, plus the base of all the kilos sold.

    The margin uses only the lines whose lot cost is known.
    """
    rows = _rows(session, f"""
        SELECT COALESCE(t.product_name, t.description) AS product,
               SUM(CASE WHEN lower(t.unit) = :unit THEN t.quantity ELSE 0 END) AS kilos,
               SUM(ROUND(t.quantity * t.unit_price, 2)) AS base,
               SUM(CASE WHEN lower(t.unit) = :unit THEN ROUND(t.quantity * t.unit_price, 2) ELSE 0 END) AS kg_base,
               SUM(t.quantity * p.avg_cost_per_unit) AS cost,
               SUM(CASE WHEN p.avg_cost_per_unit IS NOT NULL THEN ROUND(t.quantity * t.unit_price, 2) END) AS costed_base
        FROM invoice_item t
        JOIN invoice_balance b ON b.invoice_id = t.invoice_id
        LEFT JOIN order_item_pricing p ON p.order_item_id = t.order_item_id
        WHERE t.deleted_at IS NULL AND {_COUNTED_IN_PERIOD}
        GROUP BY 1 ORDER BY base DESC
    """, **params)
    out = []
    kg_base = Decimal("0")
    for r in rows:
        kg_base += r["kg_base"] or 0
        cost = None if r["cost"] is None else Decimal(r["cost"]).quantize(Decimal("0.01"))
        out.append(s.ProductRevenue(
            product=r["product"], kilos=r["kilos"], base=r["base"],
            avg_price_per_kg=None if not r["kilos"] else (r["kg_base"] / r["kilos"]).quantize(Decimal("0.01")),
            cost=cost, margin=None if cost is None else _ratio(r["costed_base"] - cost, r["costed_base"]),
        ))
    return out, kg_base


def _waste(session: Session, params: dict) -> list[s.WasteRow]:
    """Stock written off in the period by reason, valued at the lot cost."""
    rows = _rows(session, """
        SELECT j.reason, SUM(j.quantity) AS quantity, COALESCE(SUM(j.quantity * ls.total_cost_per_unit), 0) AS cost
        FROM lot_adjustment j JOIN lot_stock ls ON ls.lot_id = j.lot_id
        WHERE j.deleted_at IS NULL AND j.adjusted_at::date BETWEEN :start AND :end
        GROUP BY j.reason ORDER BY cost DESC
    """, **params)
    return [s.WasteRow(reason=r["reason"], quantity=r["quantity"], cost=Decimal(r["cost"]).quantize(Decimal("0.01")))
            for r in rows]


def _funnel(session: Session, params: dict) -> tuple[list[s.FunnelStep], Decimal | None, Decimal | None]:
    """Customers that reached each status in the period, the conversion rate and the days to become a customer."""
    owner = "COALESCE(h.company_id, h.contact_id)"
    reached = {r["status"]: r["count"] for r in _rows(session, f"""
        SELECT h.new_value AS status, COUNT(DISTINCT {owner}) AS count FROM status_change h
        WHERE h.deleted_at IS NULL AND h.field = 'customer_status' AND h.new_value IS NOT NULL
          AND h.changed_at::date BETWEEN :start AND :end
        GROUP BY h.new_value
    """, **params)}
    steps = [s.FunnelStep(status=status.value, count=reached.get(status.value, 0)) for status in e.CustomerStatus]
    moved = session.execute(text(f"""
        SELECT COUNT(DISTINCT {owner}) FROM status_change h
        WHERE h.deleted_at IS NULL AND h.field = 'customer_status' AND h.changed_at::date BETWEEN :start AND :end
    """), params).scalar_one()
    days = session.execute(text(f"""
        SELECT AVG(EXTRACT(EPOCH FROM (won.at - first.at)) / 86400) FROM (
            SELECT {owner} AS who, MIN(h.changed_at) AS at FROM status_change h
            WHERE h.deleted_at IS NULL AND h.field = 'customer_status' AND h.new_value = :won
              AND h.changed_at::date BETWEEN :start AND :end
            GROUP BY 1
        ) won JOIN (
            SELECT {owner} AS who, MIN(h.changed_at) AS at FROM status_change h
            WHERE h.deleted_at IS NULL AND h.field = 'customer_status' GROUP BY 1
        ) first ON first.who = won.who
    """), {**params, "won": CUSTOMER_REACHED}).scalar_one()
    avg_days = None if days is None else Decimal(days).quantize(Decimal("0.1"))
    return steps, _ratio(reached.get(CUSTOMER_REACHED, 0), moved), avg_days


def _avg_days_to_pay(session: Session, params: dict) -> Decimal | None:
    """Average days from issue to the last payment, over the fully paid documents of the period."""
    days = session.execute(text(f"""
        SELECT AVG((SELECT MAX(y.paid_at)::date FROM payment y WHERE y.invoice_id = b.invoice_id
                    AND y.deleted_at IS NULL) - b.issue_date)
        FROM invoice_balance b
        WHERE {_COUNTED_IN_PERIOD} AND b.paid_amount >= b.total_amount AND b.total_amount > 0
    """), params).scalar_one()
    return None if days is None else Decimal(days).quantize(Decimal("0.1"))


def get_analytics(session: Session, start: date | None = None, end: date | None = None) -> s.AnalyticsOut:
    """Every figure of the analysis page for the period [start, end] (default: this year so far)."""
    cfg = settings.analytics
    end = end or date.today()
    start = start or end.replace(month=1, day=1)
    params = {"start": start, "end": end, "counted": COUNTED, "unit": cfg.weight_unit.lower()}
    by_month = _by_month(session, params)
    revenue = sum((m.revenue for m in by_month), Decimal("0"))
    documents = sum(m.documents for m in by_month)
    by_product, kg_base = _by_product(session, params)
    kilos = sum((p.kilos for p in by_product), Decimal("0"))
    customers = _by_customer(session, params, revenue)
    biggest = sum((c.revenue for c in customers[: cfg.concentration_customers]), Decimal("0"))
    funnel, conversion, days_to_customer = _funnel(session, params)
    return s.AnalyticsOut(
        start=start, end=end, revenue=revenue, documents=documents, kilos=kilos,
        avg_price_per_kg=None if not kilos else (kg_base / kilos).quantize(Decimal("0.01")),
        by_month=by_month, top_customers=customers[: cfg.top_customers],
        concentration=_ratio(biggest, revenue) or Decimal("0"),
        by_customer_type=_by_customer_type(session, params), by_product=by_product,
        waste=_waste(session, params), funnel=funnel, conversion_rate=conversion,
        avg_days_to_customer=days_to_customer,
        avg_days_to_pay=_avg_days_to_pay(session, params),
    )
