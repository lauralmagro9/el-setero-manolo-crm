"""Business logic for payments and for what is still to collect (derived from the view invoice_balance)."""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...config import settings
from ..view_models import InvoiceBalance
from . import deletion
from . import tasks as tasks_svc
from .errors import ConflictError, InvalidReferenceError, NotFoundError

# Value of invoice_balance.status for a fully paid invoice (see views.py)
PAID_STATUS = "pagada"
# Stored states of the documents that can be collected (the others were replaced or voided)
COLLECTABLE = e.InvoiceStatus.ISSUED.value


def paid_invoice_ids(session: Session, invoice_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Return which of those invoices are fully paid."""
    if not invoice_ids:
        return set()
    return set(session.scalars(
        select(InvoiceBalance.invoice_id).where(
            InvoiceBalance.invoice_id.in_(invoice_ids), InvoiceBalance.status == PAID_STATUS
        )
    ))


def get_balance(session: Session, invoice_id: uuid.UUID) -> InvoiceBalance:
    """Return the total, paid and outstanding amounts of a document or raise NotFoundError."""
    balance = session.get(InvoiceBalance, invoice_id)
    if balance is None:
        raise NotFoundError("Factura no encontrada")
    return balance


def due_date(company: m.Company | None, issue_date: date) -> date:
    """When a document issued on `issue_date` has to be paid: the company's terms or the default ones."""
    cfg = settings.invoicing.payments
    if company is None:
        days = cfg.individual_terms_days
    else:
        days = company.payment_terms_days if company.payment_terms_days is not None else cfg.default_terms_days
    return issue_date + timedelta(days=days)


def _collectable(session: Session, invoice_id: uuid.UUID) -> InvoiceBalance:
    """The balance of a document that can receive payments (an issued one that still counts)."""
    balance = get_balance(session, invoice_id)
    if balance.stored_status != COLLECTABLE:
        raise ConflictError("Este documento ya no se cobra: se anuló o lo sustituye otro")
    if balance.rectification_type == e.RectificationType.DIFFERENCES.value:
        raise ConflictError("Una rectificación por diferencias se cobra en el documento original que rectifica")
    return balance


def add_payment(session: Session, invoice_id: uuid.UUID, data: s.PaymentIn) -> m.Payment:
    """Record a payment (possibly partial); it cannot exceed what is still outstanding."""
    balance = _collectable(session, invoice_id)
    if data.amount > balance.outstanding_amount:
        raise InvalidReferenceError(f"El cobro supera lo pendiente ({balance.outstanding_amount} €)")
    payment = m.Payment(
        invoice_id=invoice_id, amount=data.amount, method=data.method, reference=data.reference,
        paid_at=data.paid_at or datetime.now().replace(microsecond=0),
    )
    session.add(payment)
    session.commit()
    tasks_svc.on_payment(session, invoice_id)
    return payment


def set_payment_method(
    session: Session, invoice_id: uuid.UUID, payment_id: uuid.UUID, method: e.PaymentMethod | None
) -> None:
    """Correct how a payment of a document was made."""
    payment = session.get(m.Payment, payment_id)
    if payment is None or payment.invoice_id != invoice_id:
        raise NotFoundError("Cobro no encontrado")
    payment.method = method
    session.commit()


def delete_payment(session: Session, invoice_id: uuid.UUID, payment_id: uuid.UUID) -> None:
    """Remove one payment of a document (e.g. recorded by mistake)."""
    payment = session.get(m.Payment, payment_id)
    if payment is None or payment.invoice_id != invoice_id:
        raise NotFoundError("Cobro no encontrado")
    deletion.delete_record(session, m.Payment, payment_id)


def set_paid(
    session: Session, invoice_id: uuid.UUID, paid: bool,
    method: e.PaymentMethod | None = None, paid_at: datetime | None = None,
) -> None:
    """Mark an invoice as paid (a payment of what is outstanding) or pending (its payments are deleted)."""
    if paid:
        outstanding = _collectable(session, invoice_id).outstanding_amount
        if outstanding and outstanding > 0:
            session.add(m.Payment(
                invoice_id=invoice_id, amount=outstanding, method=method,
                paid_at=paid_at or datetime.now().replace(microsecond=0),
            ))
            session.commit()
            tasks_svc.on_payment(session, invoice_id)
        return
    for payment_id in session.scalars(select(m.Payment.id).where(m.Payment.invoice_id == invoice_id)).all():
        deletion.delete_record(session, m.Payment, payment_id)


def _bucket_labels(limits: list[int]) -> list[str]:
    """Labels of the lateness groups: not due yet, 1-30, 31-60... and more than the last limit."""
    labels = ["Sin vencer"]
    start = 1
    for limit in limits:
        labels.append(f"{start}-{limit} días")
        start = limit + 1
    labels.append(f"Más de {limits[-1]} días" if limits else "Vencido")
    return labels


def invoices_of_company(company_id: uuid.UUID) -> Select:
    """Select the ids of the documents of a company: to its name or, in receipts to an individual, those of
    its orders and its people (a VDA receipt never names the company, only its order or contact do)."""
    return (
        select(m.Invoice.id)
        .outerjoin(m.Order, m.Order.id == m.Invoice.order_id)
        .outerjoin(m.Contact, m.Contact.id == m.Order.contact_id)
        .where(or_(m.Invoice.company_id == company_id, m.Invoice.company_id.is_(None) & or_(
            m.Order.company_id == company_id, m.Contact.company_id == company_id)))
    )


def invoices_by_payment(payment: e.PaymentFilter, today: date | None = None) -> Select:
    """Select the ids of the documents that are paid, still to collect or overdue."""
    query = select(InvoiceBalance.invoice_id)
    if payment == e.PaymentFilter.PAID:
        return query.where(InvoiceBalance.status == PAID_STATUS)
    query = query.where(InvoiceBalance.stored_status == COLLECTABLE, InvoiceBalance.outstanding_amount > 0)
    if payment == e.PaymentFilter.OVERDUE:
        query = query.where(InvoiceBalance.due_date < (today or date.today()))
    return query


def overdue_balances(session: Session, today: date) -> list[InvoiceBalance]:
    """Issued documents past their due date with something still to collect."""
    return list(session.scalars(
        select(InvoiceBalance).where(
            InvoiceBalance.stored_status == COLLECTABLE, InvoiceBalance.outstanding_amount > 0,
            InvoiceBalance.due_date < today,
        )
    ))


def receivables(session: Session, today: date | None = None, company_id: uuid.UUID | None = None) -> s.ReceivablesOut:
    """What is still to collect (from one company or from all), grouped by days overdue ([invoicing.payments] aging_buckets)."""
    today = today or date.today()
    limits = sorted(settings.invoicing.payments.aging_buckets)
    labels = _bucket_labels(limits)
    totals = [Decimal("0")] * len(labels)
    counts = [0] * len(labels)
    query = select(InvoiceBalance).where(
        InvoiceBalance.stored_status == COLLECTABLE, InvoiceBalance.outstanding_amount > 0,
    )
    if company_id:
        query = query.where(InvoiceBalance.invoice_id.in_(invoices_of_company(company_id)))
    rows = session.scalars(query).all()
    contacts = {order_id: contact for order_id, contact in session.execute(
        select(m.Order.id, m.Contact).join(m.Contact, m.Contact.id == m.Order.contact_id)
        .where(m.Order.id.in_([row.order_id for row in rows if row.company_id is None and row.order_id]))
    ).unique()}
    items = []
    for row in rows:
        days = max(0, (today - row.due_date).days) if row.due_date else 0
        index = 0 if days == 0 else next((i + 1 for i, limit in enumerate(limits) if days <= limit), len(labels) - 1)
        totals[index] += row.outstanding_amount
        counts[index] += 1
        items.append(s.ReceivableOut(
            id=row.invoice_id, invoice_number=row.invoice_number, customer_name=row.customer_name,
            company_id=row.company_id, contact=contacts.get(row.order_id) if row.company_id is None else None,
            issue_date=row.issue_date, due_date=row.due_date,
            days_overdue=days, outstanding=row.outstanding_amount,
        ))
    items.sort(key=lambda i: (-i.days_overdue, i.due_date or today))
    return s.ReceivablesOut(
        total=sum(totals, Decimal("0")), overdue_total=sum(totals[1:], Decimal("0")),
        buckets=[s.AgingBucket(label=label, total=total, count=count)
                 for label, total, count in zip(labels, totals, counts)],
        invoices=items,
    )
