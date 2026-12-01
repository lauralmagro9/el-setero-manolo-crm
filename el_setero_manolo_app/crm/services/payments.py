"""Business logic for the payment state of invoices (derived from their payments)."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ... import models as m
from ..view_models import InvoiceBalance
from . import deletion

# Value of invoice_balance.status for a fully paid invoice (see views.py)
PAID_STATUS = "pagada"


def paid_invoice_ids(session: Session, invoice_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Return which of those invoices are fully paid."""
    if not invoice_ids:
        return set()
    return set(session.scalars(
        select(InvoiceBalance.invoice_id).where(
            InvoiceBalance.invoice_id.in_(invoice_ids), InvoiceBalance.status == PAID_STATUS
        )
    ))


def set_paid(session: Session, invoice_id: uuid.UUID, paid: bool) -> None:
    """Mark an invoice as paid (a payment of what is outstanding) or pending (its payments are deleted)."""
    if paid:
        outstanding = session.scalar(
            select(InvoiceBalance.outstanding_amount).where(InvoiceBalance.invoice_id == invoice_id)
        )
        if outstanding and outstanding > 0:
            session.add(m.Payment(
                invoice_id=invoice_id, amount=outstanding, paid_at=datetime.now().replace(microsecond=0)
            ))
            session.commit()
        return
    for payment_id in session.scalars(select(m.Payment.id).where(m.Payment.invoice_id == invoice_id)).all():
        deletion.delete_record(session, m.Payment, payment_id)
