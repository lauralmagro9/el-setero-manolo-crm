"""Key figures for the home screen."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Date, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ... import schemas as s
from .. import view_models as v
from ...config import settings
from .interactions import count_pending


def _count_since(session: Session, since: datetime) -> int:
    """Return how many interactions happened since `since`."""
    return session.scalar(
        select(func.count()).select_from(m.Interaction).where(m.Interaction.occurred_at >= since)
    ) or 0


# Invoice states (view invoice_balance) with nothing to collect
SETTLED_STATUSES = ("pagada", "borrador", "anulada", "convertido", "rectificada", "sustituido")


def _orders_amount(session: Session, *conditions) -> tuple[Decimal, int, int]:
    """Return (amount, orders, orders with some unpriced line) of the orders matching `conditions`.

    The amount is quantity x agreed price (VAT included), rounded per line like the orders table.
    """
    line = func.round(m.OrderItem.quantity * m.OrderItem.agreed_unit_price_after_tax, 2)
    unpriced = and_(m.OrderItem.id.is_not(None), m.OrderItem.agreed_unit_price_after_tax.is_(None))
    amount, orders, missing = session.execute(
        select(
            func.coalesce(func.sum(line), 0),
            func.count(m.Order.id.distinct()),
            func.count(m.Order.id.distinct()).filter(unpriced),
        )
        .select_from(m.Order)
        .outerjoin(m.OrderItem, m.OrderItem.order_id == m.Order.id)
        .where(*conditions)
    ).one()
    return Decimal(amount), orders, missing


def get_sales_summary(session: Session, today: date | None = None) -> s.SalesSummaryOut:
    """Sales of the week (from Monday) and of the month, plus what is still to collect and to deliver.

    Sales are the issued documents that count (as declared), not the orders.
    """
    today = today or date.today()
    # There is no delivery timestamp: the delivery date, or the request date when none was set
    sale_date = func.coalesce(m.Order.requested_delivery_date, cast(m.Order.requested_at, Date))

    counted = v.InvoiceBalance.stored_status == e.InvoiceStatus.ISSUED.value
    documented = or_(
        select(m.Invoice.id).where(
            m.Invoice.order_id == m.Order.id, m.Invoice.status == e.InvoiceStatus.ISSUED
        ).exists(),
        # Invoiced together with other delivery notes: the invoice may hold the order of another note
        select(m.DeliveryNote.id).where(
            m.DeliveryNote.order_id == m.Order.id, m.DeliveryNote.invoice_id.is_not(None),
            m.DeliveryNote.deleted_at.is_(None),
        ).exists(),
    )

    def period(start: date) -> s.SalesPeriod:
        """Revenue of the documents that count and delivered orders still without document, since `start`."""
        total, documents = session.execute(
            select(
                func.coalesce(func.sum(v.InvoiceBalance.total_before_tax + v.InvoiceBalance.compensation_amount), 0),
                func.count(),
            ).where(counted, v.InvoiceBalance.operation_date >= start, v.InvoiceBalance.operation_date <= today)
        ).one()
        undocumented = session.scalar(
            select(func.count()).select_from(m.Order).where(
                m.Order.status == e.OrderStatus.DELIVERED, sale_date >= start, sale_date <= today, ~documented,
            )
        )
        return s.SalesPeriod(start=start, total=Decimal(total), documents=documents, undocumented_orders=undocumented)

    pending_total, pending_orders, pending_missing = _orders_amount(
        session, m.Order.status.not_in([e.OrderStatus.DELIVERED, e.OrderStatus.CANCELLED])
    )
    outstanding, invoices = session.execute(
        select(func.coalesce(func.sum(v.InvoiceBalance.outstanding_amount), 0), func.count())
        .select_from(v.InvoiceBalance)
        .where(v.InvoiceBalance.status.not_in(SETTLED_STATUSES), v.InvoiceBalance.outstanding_amount > 0)
    ).one()
    return s.SalesSummaryOut(
        week=period(today - timedelta(days=today.weekday())),
        month=period(today.replace(day=1)),
        outstanding_total=Decimal(outstanding), outstanding_invoices=invoices,
        undelivered_total=pending_total, undelivered_orders=pending_orders,
        undelivered_missing_price=pending_missing,
    )


def get_dashboard(session: Session, today: date | None = None) -> s.DashboardOut:
    """Compute every figure of the dashboard."""
    cfg = settings.dashboard
    today = today or date.today()
    now = datetime.combine(today, datetime.max.time())

    # Companies and private customers: each has its own status (a company's contacts share the company's)
    counts: dict = {}
    for model, *conditions in (
        (m.Company, m.Company.customer_status.is_not(None)),
        (m.Contact, m.Contact.company_id.is_(None), m.Contact.customer_status.is_not(None)),
    ):
        rows = session.execute(
            select(model.customer_status, func.count()).where(*conditions).group_by(model.customer_status)
        ).all()
        for status, count in rows:
            counts[status] = counts.get(status, 0) + count
    customers_by_status = [
        s.StatusCount(customer_status=status, count=counts.get(status, 0)) for status in e.CustomerStatus
    ]

    limit = today + timedelta(days=cfg.expiry_alert_days)
    expiring = session.scalars(
        select(v.LotStock)
        .where(
            v.LotStock.status.in_(["disponible", "reservado"]),
            v.LotStock.expiry_date.is_not(None),
            v.LotStock.expiry_date >= today,
            v.LotStock.expiry_date <= limit,
        )
        .order_by(v.LotStock.expiry_date)
    ).all()
    low_stock = session.scalars(
        select(v.LotStock)
        .where(v.LotStock.status == "disponible", v.LotStock.available_quantity <= cfg.low_stock_threshold)
        .order_by(v.LotStock.available_quantity)
    ).all()
    recent = session.scalars(
        select(m.Interaction).order_by(m.Interaction.occurred_at.desc()).limit(cfg.recent_activity_limit)
    ).unique().all()
    unassigned = session.scalar(
        select(func.count()).select_from(m.Interaction).where(
            m.Interaction.company_id.is_(None),
            m.Interaction.contact_id.is_(None),
            m.Interaction.source == e.InteractionSource.VOICE_NOTE,
        )
    ) or 0

    return s.DashboardOut(
        customers_by_status=customers_by_status,
        interactions_short_window=_count_since(session, now - timedelta(days=cfg.short_window_days)),
        interactions_long_window=_count_since(session, now - timedelta(days=cfg.long_window_days)),
        short_window_days=cfg.short_window_days,
        long_window_days=cfg.long_window_days,
        pending_interactions=count_pending(session),
        unassigned_voice_notes=unassigned,
        expiring_lots=[s.LotAlert.model_validate(r) for r in expiring],
        low_stock_lots=[s.LotAlert.model_validate(r) for r in low_stock],
        recent_interactions=[s.InteractionOut.model_validate(r) for r in recent],
    )
