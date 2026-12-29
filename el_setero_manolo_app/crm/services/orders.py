"""Business logic for customer orders."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...utils import paginate
from . import alerts as alerts_svc
from . import deletion
from . import interactions as interactions_svc
from . import invoices as invoices_svc
from . import payments as payments_svc
from . import tasks as tasks_svc
from .errors import ConflictError, InvalidReferenceError, NotFoundError


def list_orders(
    session: Session,
    *,
    statuses: list[e.OrderStatus] | None = None,
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    created_by_agent: bool | None = None,
    product_id: uuid.UUID | None = None,
    delivery_from: date | None = None,
    delivery_to: date | None = None,
    page: int = 1,
    page_size: int = 25,
):
    """Return (orders, total) matching the filters, newest request first.

    `statuses` keeps the orders in any of them, `product_id` those with a line of the product, and
    `delivery_from` / `delivery_to` (both included) those with a delivery date in the range.
    """
    query = select(m.Order).order_by(m.Order.requested_at.desc(), m.Order.id)
    if statuses:
        query = query.where(m.Order.status.in_(statuses))
    if company_id:
        query = query.where(m.Order.company_id == company_id)
    if contact_id:
        query = query.where(m.Order.contact_id == contact_id)
    if created_by_agent is not None:
        query = query.where(m.Order.created_by_agent.is_(created_by_agent))
    if product_id:
        query = query.where(m.Order.id.in_(select(m.OrderItem.order_id).where(
            m.OrderItem.product_id == product_id, m.OrderItem.deleted_at.is_(None))))
    if delivery_from:
        query = query.where(m.Order.requested_delivery_date >= delivery_from)
    if delivery_to:
        query = query.where(m.Order.requested_delivery_date <= delivery_to)
    return paginate(session, query.options(selectinload(m.Order.items)), page, page_size)


def last_prices(
    session: Session, *, company_id: uuid.UUID | None = None, contact_id: uuid.UUID | None = None,
    exclude_order_id: uuid.UUID | None = None,
) -> list[s.LastPriceOut]:
    """Return the latest price agreed for each product with a company (its people included) or a private customer.

    Cancelled orders do not count, nor `exclude_order_id` (the one being edited).
    """
    if not company_id and not contact_id:
        return []
    query = (
        select(m.OrderItem.product_id, m.OrderItem.unit, m.OrderItem.agreed_unit_price_after_tax, m.Order.requested_at)
        .join(m.Order, m.Order.id == m.OrderItem.order_id)
        .outerjoin(m.Contact, m.Contact.id == m.Order.contact_id)
        .where(
            m.OrderItem.agreed_unit_price_after_tax.is_not(None), m.OrderItem.deleted_at.is_(None),
            m.Order.deleted_at.is_(None), m.Order.status != e.OrderStatus.CANCELLED,
            or_(m.Order.company_id == company_id, m.Contact.company_id == company_id) if company_id
            else m.Order.contact_id == contact_id,
        )
        .distinct(m.OrderItem.product_id)
        .order_by(m.OrderItem.product_id, m.Order.requested_at.desc(), m.OrderItem.id)
    )
    if exclude_order_id:
        query = query.where(m.Order.id != exclude_order_id)
    return [s.LastPriceOut(**row) for row in session.execute(query).mappings()]


def get_order(session: Session, order_id: uuid.UUID) -> m.Order:
    """Return an order or raise NotFoundError."""
    order = session.get(m.Order, order_id)
    if order is None:
        raise NotFoundError("Pedido no encontrado")
    return order


def to_out(session: Session, orders: list[m.Order]) -> list[s.OrderOut]:
    """Build the API representation of some orders, with their current invoices and payment state.

    Only the documents in force are listed: drafts and issued documents, not those converted into a
    REAGP receipt, rectified, replaced or voided; nor rectifications by differences, which are
    collected on their original. An order delivered with a delivery note also lists the invoice that
    groups the note.
    """
    hidden = [status for status in e.NOT_COUNTED_STATUSES if status != e.InvoiceStatus.DRAFT]
    invoices = session.scalars(
        select(m.Invoice)
        .where(
            m.Invoice.order_id.in_([o.id for o in orders]), m.Invoice.status.not_in(hidden),
            m.Invoice.rectification_type.is_distinct_from(e.RectificationType.DIFFERENCES),
        )
        .order_by(m.Invoice.created_at, m.Invoice.id)
    ).unique().all()
    notes = {note.order_id: note for note in session.scalars(
        select(m.DeliveryNote).where(m.DeliveryNote.order_id.in_([o.id for o in orders]))).unique()}
    grouped = {order_id: invoices_svc.current_document(note.invoice)
               for order_id, note in notes.items() if note.invoice is not None}
    paid = payments_svc.paid_invoice_ids(session, [i.id for i in [*invoices, *grouped.values()]])
    result = []
    for order in orders:
        out = s.OrderOut.model_validate(order)
        own = [i for i in invoices if i.order_id == order.id]
        document = grouped.get(order.id)
        if document is not None and document.status not in hidden and document not in own:
            own.append(document)
        out.invoices = [s.OrderInvoiceRef(id=i.id, invoice_number=i.invoice_number, paid=i.id in paid) for i in own]
        if order.id in notes:
            out.delivery_note = s.DeliveryNoteRef.model_validate(notes[order.id])
        result.append(out)
    return result


def _check_customer(
    session: Session, company_id: uuid.UUID | None, contact_id: uuid.UUID | None
) -> m.Company | None:
    """Return the company and verify that the contact (if any) belongs to it.

    An order without company (receipt to an individual) accepts any existing contact.
    """
    company = session.get(m.Company, company_id) if company_id else None
    if company_id and company is None:
        raise NotFoundError("Empresa no encontrada")
    if contact_id:
        contact = session.get(m.Contact, contact_id)
        if contact is None or (company and contact.company_id != company.id):
            raise InvalidReferenceError("El contacto no existe o no pertenece a la empresa")
    return company


def _check_product(session: Session, product_id: uuid.UUID, quantity: Decimal) -> m.Product:
    """Return the active product and verify the quantity is positive."""
    product = session.get(m.Product, product_id)
    if product is None or not product.is_active:
        raise InvalidReferenceError(f"Producto no encontrado: {product_id}")
    if quantity <= 0:
        raise InvalidReferenceError(f"Cantidad no válida para {product.name}")
    return product


def create_order(
    session: Session,
    *,
    company_id: uuid.UUID | None,
    items: list[dict],
    contact_id: uuid.UUID | None = None,
    delivery_date: date | None = None,
    interaction: m.Interaction | None = None,
    created_by_agent: bool = False,
    force_link: bool = False,
    notes: str | None = None,
) -> m.Order:
    """Create an order with its lines and commit it; every id and quantity is validated first.

    `items` are dicts with `product_id` (UUID), `quantity` (Decimal) and optionally `unit` and
    `agreed_unit_price_after_tax`. Without `company_id` the order is from a private customer.
    `interaction` is the voice note the order comes from: it is linked to the customer when it has
    none yet (or always when `force_link`). Without a delivery date an alert asks the user for it.
    """
    company = _check_customer(session, company_id, contact_id)
    if not items:
        raise InvalidReferenceError("El pedido no tiene líneas")
    lines = []
    for item in items:
        product = _check_product(session, item["product_id"], item["quantity"])
        lines.append(m.OrderItem(
            product_id=product.id, quantity=item["quantity"], unit=item.get("unit") or product.base_unit,
            agreed_unit_price_after_tax=item.get("agreed_unit_price_after_tax"),
        ))
    order = m.Order(
        company_id=company.id if company else None, contact_id=contact_id, notes=notes, requested_at=datetime.now().replace(microsecond=0),
        requested_delivery_date=delivery_date, status=e.OrderStatus.NEW,
        source_interaction_id=interaction.id if interaction else None,
        created_by_agent=created_by_agent, items=lines,
    )
    session.add(order)
    session.commit()
    if delivery_date is None:
        # The order is kept: the user is asked to fill in the date instead of losing the request
        alerts_svc.create_alert(
            session, type=e.AlertType.MISSING_DELIVERY_DATE, severity=e.AlertSeverity.WARNING,
            message=f"El pedido de {company.name if company else 'un particular'} no tiene fecha de entrega: complétala.",
            order_id=order.id, company_id=order.company_id, interaction_id=interaction.id if interaction else None,
            dedupe_key=f"{e.AlertType.MISSING_DELIVERY_DATE}:order:{order.id}",
        )
    if interaction and (force_link or interaction.company_id is None):
        interactions_svc.update_interaction(
            session, interaction.id, s.InteractionUpdate(company_id=company.id if company else None, contact_id=contact_id)
        )
    return order


def notify_note_processed(session: Session, interaction: m.Interaction, order_id: uuid.UUID | None) -> None:
    """Raise the "note processed" alert: who the note was linked to and the order created, if any.

    The alert carries the data (`data`) so the user can check it and edit it from the notification.
    """
    session.refresh(interaction)
    company, contact = interaction.company, interaction.contact
    order = session.get(m.Order, order_id) if order_id else None
    contact_name = f"{contact.first_name} {contact.last_name or ''}".strip() if contact else None
    parts = [f"Nota procesada: vinculada a {company.name}" if company else "Nota procesada: sin empresa vinculada"]
    if contact_name and not company:
        parts[0] = f"Nota procesada: vinculada a {contact_name} (particular)"
    elif contact_name:
        parts[0] += f" ({contact_name})"
    if order:
        lines = ", ".join(f"{i.quantity.normalize():f} {i.unit} de {i.product.label}" for i in order.items)
        delivery = f"{order.requested_delivery_date:%d/%m/%Y}" if order.requested_delivery_date else "sin fecha"
        parts.append(f"Pedido creado: {lines} (entrega: {delivery}).")
    alerts_svc.create_alert(
        session, type=e.AlertType.NOTE_PROCESSED, severity=e.AlertSeverity.INFO, message=" ".join(parts),
        interaction_id=interaction.id, company_id=company.id if company else None, order_id=order_id,
        data={
            "company_name": company.name if company else None,
            "contact_id": str(contact.id) if contact else None,
            "contact_name": contact_name,
        },
        dedupe_key=f"{e.AlertType.NOTE_PROCESSED}:interaction:{interaction.id}",
    )


def _update_items(session: Session, order: m.Order, items: list[s.OrderItemIn]) -> None:
    """Make the lines of `order` match `items`: change the ones with id, add the new, remove the rest."""
    if not items:
        raise InvalidReferenceError("El pedido no tiene líneas")
    by_id = {line.id: line for line in order.items}
    for item in items:
        _check_product(session, item.product_id, item.quantity)
        if item.id is not None and item.id not in by_id:
            raise InvalidReferenceError("Una de las líneas no pertenece al pedido")
    kept = {item.id for item in items if item.id}
    for line_id in by_id.keys() - kept:
        deletion.delete_record(session, m.OrderItem, line_id)
    for item in items:
        product = session.get(m.Product, item.product_id)
        unit = item.unit or product.base_unit
        if item.id is None:
            session.add(m.OrderItem(
                order_id=order.id, product_id=product.id, quantity=item.quantity, unit=unit,
                agreed_unit_price_after_tax=item.agreed_unit_price_after_tax,
            ))
        else:
            line = by_id[item.id]
            line.product_id, line.quantity, line.unit = product.id, item.quantity, unit
            if "agreed_unit_price_after_tax" in item.model_fields_set:
                line.agreed_unit_price_after_tax = item.agreed_unit_price_after_tax
    session.flush()


def update_order(session: Session, order_id: uuid.UUID, data: s.OrderUpdate) -> m.Order:
    """Apply the fields sent in `data`; the contact must belong to the (new) company."""
    order = get_order(session, order_id)
    changes = data.model_dump(exclude_unset=True)
    items = data.items if "items" in changes else None
    changes.pop("items", None)
    company_id = changes.get("company_id", order.company_id)
    contact_id = changes.get("contact_id", order.contact_id)
    _check_customer(session, company_id, contact_id)
    if items is not None:
        _update_items(session, order, items)
    status_changed = "status" in changes and changes["status"] != order.status
    for key, value in changes.items():
        setattr(order, key, value)
    session.commit()
    session.expire(order)
    order = session.get(m.Order, order_id)
    if status_changed:
        tasks_svc.on_order_status(session, order)
    return order


def delete_order(session: Session, order_id: uuid.UUID) -> None:
    """Soft-delete an order with its lines, reservations, tasks and alerts.

    Refused while an invoice in force or a delivery note documents it. Voided documents do not
    count: they stay, without the order.
    """
    # Same lock as when invoicing or delivering the order, so both cannot happen at once
    session.execute(select(m.Order.id).where(m.Order.id == order_id).with_for_update())
    out = to_out(session, [get_order(session, order_id)])[0]
    if out.invoices:
        numbers = ", ".join(i.invoice_number or "en borrador" for i in out.invoices)
        raise ConflictError(f"No se puede borrar: el pedido tiene factura ({numbers}). Anúlala antes")
    if out.delivery_note:
        raise ConflictError("No se puede borrar: el pedido tiene una hoja de entrega. Bórrala antes")
    deletion.delete_record(session, m.Order, order_id)
