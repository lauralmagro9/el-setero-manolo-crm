"""Figures to take decisions: sales, kilos by product and customer, conversion and collection.

Except the kilos (see `_kilos`), everything is computed on the documents that still count as sales (issued; not voided, converted or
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
NOT_CONTACTED = e.CustomerStatus.TO_CONTACT.value
INDIVIDUALS = "Particulares"  # sales to individuals without a contact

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


def _sales(session: Session, params: dict) -> tuple[Decimal, int]:
    """Revenue and number of the documents of the period."""
    [row] = _rows(session, f"""
        SELECT COALESCE(SUM(b.total_before_tax + b.compensation_amount), 0) AS revenue, COUNT(*) AS documents
        FROM invoice_balance b WHERE {_COUNTED_IN_PERIOD}
    """, **params)
    return Decimal(row["revenue"]), row["documents"]


def _kilos(session: Session, params: dict) -> s.KilosOut:
    """Kilos sold and on order by product, by customer and by both; each kilo counts once.

    Sold: lines of the documents that count, delivery notes still to be invoiced and orders delivered
    without any document. On order: orders neither delivered nor cancelled, without any document. The
    orders have no delivery timestamp: they are dated by their delivery date, else by their request.
    Products that share their name are told apart by their species and description.
    """
    rows = _rows(session, f"""
        WITH line AS (
            SELECT t.product_id, COALESCE(t.product_name, t.description) AS product_name, t.quantity, t.unit,
                   COALESCE(b.company_id, o.company_id) AS company_id, o.contact_id, TRUE AS is_sold
            FROM invoice_item t JOIN invoice_balance b ON b.invoice_id = t.invoice_id
            LEFT JOIN orders o ON o.id = b.order_id
            WHERE t.deleted_at IS NULL AND {_COUNTED_IN_PERIOD}
            UNION ALL
            SELECT x.product_id, COALESCE(x.product_name, x.description), x.quantity, x.unit, n.company_id, NULL, TRUE
            FROM delivery_note_item x JOIN delivery_note n ON n.id = x.delivery_note_id
            WHERE x.deleted_at IS NULL AND n.deleted_at IS NULL AND n.invoice_id IS NULL
              AND n.delivery_date BETWEEN :start AND :end
            UNION ALL
            SELECT i.product_id, NULL, i.quantity, i.unit, o.company_id, o.contact_id, o.status = :delivered
            FROM order_item i JOIN orders o ON o.id = i.order_id
            WHERE i.deleted_at IS NULL AND o.deleted_at IS NULL AND o.status <> :cancelled
              AND COALESCE(o.requested_delivery_date, o.requested_at::date) BETWEEN :start AND :end
              AND NOT EXISTS (SELECT 1 FROM invoice_balance b WHERE b.order_id = o.id AND b.stored_status = :counted)
              AND NOT EXISTS (SELECT 1 FROM delivery_note n WHERE n.order_id = o.id AND n.deleted_at IS NULL)
        )
        SELECT CASE WHEN EXISTS (SELECT 1 FROM product q WHERE q.name = p.name AND q.id <> p.id AND q.deleted_at IS NULL)
                    THEN CONCAT_WS(' · ', p.name, NULLIF(p.species, ''), NULLIF(p.description, ''))
                    ELSE COALESCE(p.name, l.product_name) END AS product, l.company_id,
               CASE WHEN l.company_id IS NULL THEN l.contact_id END AS contact_id,
               COALESCE(c.name, CASE WHEN l.company_id IS NULL THEN NULLIF(CONCAT_WS(' ', k.first_name, k.last_name), '') END,
                        :individuals) AS customer,
               COALESCE(SUM(l.quantity) FILTER (WHERE l.is_sold), 0) AS sold,
               COALESCE(SUM(l.quantity) FILTER (WHERE NOT l.is_sold), 0) AS ordered
        FROM line l LEFT JOIN product p ON p.id = l.product_id
        LEFT JOIN company c ON c.id = l.company_id LEFT JOIN contact k ON k.id = l.contact_id
        WHERE lower(l.unit) = :unit
        GROUP BY 1, 2, 3, 4
    """, **params, delivered=e.OrderStatus.DELIVERED.value, cancelled=e.OrderStatus.CANCELLED.value,
        individuals=INDIVIDUALS)
    detail = [s.KilosRow(**row) for row in rows]
    by_product = _grouped(detail, "product")
    order = {row.product: index for index, row in enumerate(by_product)}
    detail.sort(key=lambda r: (order[r.product], -(r.sold + r.ordered), r.customer))
    return s.KilosOut(
        sold=sum((r.sold for r in detail), Decimal("0")), ordered=sum((r.ordered for r in detail), Decimal("0")),
        by_product=by_product, by_customer=_grouped(detail, "company_id", "contact_id", "customer"),
        by_product_customer=detail,
    )


def _grouped(detail: list[s.KilosRow], *fields: str) -> list[s.KilosRow]:
    """Add up the rows that share `fields`, the most kilos first."""
    groups: dict[tuple, s.KilosRow] = {}
    for row in detail:
        key = tuple(getattr(row, field) for field in fields)
        group = groups.setdefault(key, s.KilosRow(**dict(zip(fields, key)), sold=Decimal("0"), ordered=Decimal("0")))
        group.sold += row.sold
        group.ordered += row.ordered
    return sorted(groups.values(), key=lambda r: (-(r.sold + r.ordered), r.product or r.customer or ""))


def _conversion(session: Session, params: dict) -> tuple[Decimal | None, Decimal | None]:
    """Share of the customers that moved in the period that became "Cliente", and their days to do it.

    "Por contactar" does not count as a move: the clock starts when somebody talks to them.
    """
    owner = "COALESCE(h.company_id, h.contact_id)"
    won = session.execute(text(f"""
        SELECT COUNT(DISTINCT {owner}) FROM status_change h
        WHERE h.deleted_at IS NULL AND h.field = 'customer_status' AND h.new_value = :won
          AND h.changed_at::date BETWEEN :start AND :end
    """), {**params, "won": CUSTOMER_REACHED}).scalar_one()
    moved = session.execute(text(f"""
        SELECT COUNT(DISTINCT {owner}) FROM status_change h
        WHERE h.deleted_at IS NULL AND h.field = 'customer_status' AND h.changed_at::date BETWEEN :start AND :end
          AND h.new_value IS DISTINCT FROM :not_contacted
    """), {**params, "not_contacted": NOT_CONTACTED}).scalar_one()
    days = session.execute(text(f"""
        SELECT AVG(EXTRACT(EPOCH FROM (won.at - first.at)) / 86400) FROM (
            SELECT {owner} AS who, MIN(h.changed_at) AS at FROM status_change h
            WHERE h.deleted_at IS NULL AND h.field = 'customer_status' AND h.new_value = :won
              AND h.changed_at::date BETWEEN :start AND :end
            GROUP BY 1
        ) won JOIN (
            SELECT {owner} AS who, MIN(h.changed_at) AS at FROM status_change h
            WHERE h.deleted_at IS NULL AND h.field = 'customer_status'
              AND h.new_value IS DISTINCT FROM :not_contacted
            GROUP BY 1
        ) first ON first.who = won.who
    """), {**params, "won": CUSTOMER_REACHED, "not_contacted": NOT_CONTACTED}).scalar_one()
    avg_days = None if days is None else Decimal(days).quantize(Decimal("0.1"))
    return _ratio(won, moved), avg_days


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
    end = end or date.today()
    start = start or end.replace(month=1, day=1)
    params = {"start": start, "end": end, "counted": COUNTED, "unit": settings.analytics.weight_unit.lower()}
    revenue, documents = _sales(session, params)
    conversion, days_to_customer = _conversion(session, params)
    return s.AnalyticsOut(
        start=start, end=end, revenue=revenue, documents=documents, kilos=_kilos(session, params),
        conversion_rate=conversion, avg_days_to_customer=days_to_customer,
        avg_days_to_pay=_avg_days_to_pay(session, params),
    )
