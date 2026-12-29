"""Delivery notes ("hojas de entrega"): goods handed over to a company, invoiced later all together.

A delivery note has no number and no VAT and never counts as a sale. Several pending notes of the
same company and series become one invoice of that series (`invoice_delivery_notes`), which numbers
it, adds the VAT and creates its order as any other invoice (unless the note was made from an order).
"""

import logging
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...config import settings
from ...utils import PRICE_STEP, calculate_invoice_amounts, paginate, total_factor
from . import deletion
from . import invoices as invoices_svc
from . import tasks as tasks_svc
from .errors import ConflictError, InvalidReferenceError, NotFoundError

logger = logging.getLogger(__name__)


def total(note: m.DeliveryNote) -> Decimal:
    """What the goods of a delivery note amount to, without VAT."""
    lines = [(Decimal(item.quantity), Decimal(item.unit_price)) for item in note.items]
    return calculate_invoice_amounts(lines, Decimal("0"), Decimal("0"), Decimal("0")).total


def to_out(note: m.DeliveryNote) -> s.DeliveryNoteOut:
    """Build the API representation of a delivery note, total included."""
    out = s.DeliveryNoteOut.model_validate(note)
    out.total = total(note)
    return out


def _check_type(invoice_type: e.InvoiceType) -> None:
    """Refuse a series whose sales cannot go on a delivery note (or that cannot be issued today)."""
    if invoice_type not in invoices_svc.delivery_note_types():
        raise InvalidReferenceError(f"La serie {invoice_type.value} no tiene hojas de entrega")


def create_delivery_note(session: Session, data: s.DeliveryNoteCreate, created_by: str | None) -> m.DeliveryNote:
    """Save a delivery note to a company (a new one is created from `data.new_company`).

    The company's billing data is copied, as on an invoice, and so are the product names. With
    `data.order_id` it delivers that order: its lines are linked to the order's ones, at the agreed prices.
    """
    _check_type(data.invoice_type)
    invoices_svc.check_issuer(False, data.invoice_type)
    products = {}
    for line in data.lines:
        product = session.get(m.Product, line.product_id)
        if product is None:
            raise InvalidReferenceError("Producto no encontrado")
        products[line.product_id] = product
    try:
        order = invoices_svc.order_to_document(session, data.order_id, data.company_id) if data.order_id else None
        company = invoices_svc.billing_company(session, data.company_id, data.new_company)
        note = m.DeliveryNote(
            invoice_type=data.invoice_type, company_id=company.id, delivery_date=data.delivery_date or date.today(),
            customer_name=company.billing_name, customer_tax_id=company.tax_id,
            customer_address=company.billing_address, notes=data.notes, created_by=created_by,
        )
        note.items = [
            m.DeliveryNoteItem(
                position=index, product_id=line.product_id, product_name=products[line.product_id].name,
                species=products[line.product_id].species, description=line.description,
                quantity=line.quantity, unit=line.unit, unit_price=line.unit_price,
            )
            for index, line in enumerate(data.lines)
        ]
        if order:
            _link_lines(note, order, [line.order_item_id for line in data.lines])
        session.add(note)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Delivery note %s for company %s (by %s)", note.id, company.id, created_by)
    if note.order_id:
        tasks_svc.on_order_delivered(session, note.order_id)
    return get_delivery_note(session, note.id)


def get_delivery_note(session: Session, note_id: uuid.UUID) -> m.DeliveryNote:
    """Return a delivery note with its lines or raise NotFoundError."""
    note = session.get(m.DeliveryNote, note_id)
    if note is None:
        raise NotFoundError("Hoja de entrega no encontrada")
    return note


def list_delivery_notes(
    session: Session, *, company_id: uuid.UUID | None = None, pending: bool | None = None,
    page: int = 1, page_size: int = 25,
):
    """Return (delivery notes, total), newest first; `pending` keeps those not invoiced yet (False: the invoiced ones)."""
    query = select(m.DeliveryNote).options(
        selectinload(m.DeliveryNote.order), selectinload(m.DeliveryNote.items), selectinload(m.DeliveryNote.invoice),
    ).order_by(
        m.DeliveryNote.delivery_date.desc(), m.DeliveryNote.created_at.desc(), m.DeliveryNote.id
    )
    if company_id:
        query = query.where(m.DeliveryNote.company_id == company_id)
    if pending is not None:
        query = query.where(m.DeliveryNote.invoice_id.is_(None) if pending else m.DeliveryNote.invoice_id.is_not(None))
    return paginate(session, query, page, page_size)


def link_order(session: Session, note_id: uuid.UUID, order_id: uuid.UUID) -> m.DeliveryNote:
    """Link a pending delivery note made without an order to the order it delivers.

    Both must be of the same company and share some product. The prices follow the rules of a note made
    from the order: an agreed price must be the one of the note, and a missing one is taken from it.
    """
    # Same lock as when invoicing the note, so both cannot happen at once
    session.execute(select(m.DeliveryNote.id).where(m.DeliveryNote.id == note_id).with_for_update())
    note = get_delivery_note(session, note_id)
    session.refresh(note)
    try:
        if note.invoice_id is not None:
            raise ConflictError("Esta hoja de entrega ya está facturada: no se puede ligar a un pedido")
        if note.order_id is not None:
            raise ConflictError("Esta hoja de entrega ya está ligada a un pedido")
        order = invoices_svc.order_to_document(session, order_id, note.company_id)
        _link_lines(note, order, _matching_items(note, order))
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Delivery note %s linked to order %s", note.id, order.id)
    tasks_svc.on_order_delivered(session, order_id)
    return get_delivery_note(session, note_id)


def _matching_items(note: m.DeliveryNote, order: m.Order) -> list[uuid.UUID | None]:
    """The order line of each line of the note: a free one of its product, better with the same quantity."""
    free, matches = list(order.items), []
    for line in note.items:
        same = [i for i in free if i.product_id == line.product_id]
        item = next((i for i in same if i.quantity == line.quantity), same[0] if same else None)
        if item is not None:
            free.remove(item)
        matches.append(item.id if item is not None else None)
    if not any(matches):
        raise InvalidReferenceError("La hoja de entrega y el pedido no tienen ningún producto en común")
    return matches


def _link_lines(note: m.DeliveryNote, order: m.Order, item_ids: list[uuid.UUID | None]) -> None:
    """Link a note and its lines to an order and its lines (`item_ids`), at the prices agreed in it.

    The order keeps what the customer pays (the price plus the VAT its invoice will add), except in the
    series agreed without VAT, where both prices are the same.
    """
    rate = Decimal("0") if note.invoice_type in invoices_svc.base_price_types() else invoices_svc.vat_rate(note.invoice_type)
    factor = total_factor(rate, Decimal("0"), Decimal("0"))
    prices = [(Decimal(line.unit_price) * factor).quantize(PRICE_STEP) for line in note.items]
    invoices_svc.link_order_lines(note.items, order, item_ids, prices)
    note.order = order


def delete_delivery_note(session: Session, note_id: uuid.UUID) -> None:
    """Delete a pending delivery note (soft delete); an invoiced one stays with its invoice."""
    note = get_delivery_note(session, note_id)
    if note.invoice_id is not None:
        raise ConflictError("Esta hoja de entrega ya está facturada: no se puede borrar")
    deletion.delete_record(session, m.DeliveryNote, note_id)


def _invoice_note(notes: list[m.DeliveryNote], extra: str | None) -> str | None:
    """Notes of the invoice: [invoicing.delivery_notes] invoice_note with their delivery dates (when set), then the ones given."""
    template = settings.invoicing.delivery_notes.invoice_note
    dates = ", ".join(day.strftime("%d/%m/%Y") for day in sorted({note.delivery_date for note in notes}))
    lines = [template.format(dates=dates) if template else None, extra or None]
    return "\n".join(line for line in lines if line) or None


def invoice_delivery_notes(session: Session, data: s.DeliveryNotesInvoiceIn, created_by: str | None) -> m.Invoice:
    """Issue one invoice for pending delivery notes of the same company and series (one transaction).

    The invoice has their lines in order (oldest note first) at the same prices without VAT; its series
    adds the VAT. Its operation date is the latest delivery date; its notes are the ones given (and the
    delivery dates, when [invoicing.delivery_notes] invoice_note is set).
    The notes are locked first, so two requests cannot invoice the same note twice.
    """
    session.execute(
        select(m.DeliveryNote.id).where(m.DeliveryNote.id.in_(data.delivery_note_ids)).with_for_update()
    )
    found = {n.id: n for n in session.scalars(
        select(m.DeliveryNote).where(m.DeliveryNote.id.in_(data.delivery_note_ids))
    ).unique()}
    if len(found) != len(data.delivery_note_ids):
        session.rollback()
        raise NotFoundError("Hoja de entrega no encontrada")
    notes = sorted(found.values(), key=lambda n: (n.delivery_date, n.created_at))
    problem: Exception | None = None
    if any(note.invoice_id is not None for note in notes):
        problem = ConflictError("Alguna hoja de entrega ya está facturada")
    elif len({note.company_id for note in notes}) > 1:
        problem = InvalidReferenceError("Las hojas de entrega deben ser de la misma empresa")
    elif len({note.invoice_type for note in notes}) > 1:
        problem = InvalidReferenceError("Las hojas de entrega deben ser de la misma serie")
    elif any(item.product_id is None for note in notes for item in note.items):
        problem = InvalidReferenceError("Una línea de las hojas de entrega ya no tiene producto: no se puede facturar")
    if problem is not None:
        session.rollback()
        raise problem
    request = s.InvoiceCreate(
        invoice_type=notes[0].invoice_type, buyer_type=e.BuyerType.COMPANY, company_id=notes[0].company_id,
        issue_date=data.issue_date, operation_date=notes[-1].delivery_date,
        notes=_invoice_note(notes, data.notes),
        lines=[
            s.InvoiceLineIn(product_id=item.product_id, description=item.description, unit=item.unit,
                            quantity=item.quantity, unit_price=item.unit_price)
            for note in notes for item in note.items
        ],
    )
    invoice = invoices_svc.create_invoice(session, request, created_by, delivery_notes=notes)
    logger.info("Invoice %s groups %d delivery notes", invoice.invoice_number, len(notes))
    return invoice
