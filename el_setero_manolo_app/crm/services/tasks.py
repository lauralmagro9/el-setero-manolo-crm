"""Business logic for tasks: things the user has to do about a customer, an order or an invoice.

Some tasks are created and closed by the CRM itself, whoever makes the change (the user or an agent):
- an order reaching a status of [tasks] invoice_after_statuses gets a "crear_factura" task,
  closed when an invoice of that order is issued;
- a "registrar_cobro" task is closed when its invoice is fully paid.
"""

import logging
import uuid
from datetime import date, datetime

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ... import enums as e
from ... import models as m
from ... import schemas as s
from ...config import settings
from ...utils import paginate
from ..view_models import InvoiceBalance
from .errors import ConflictError, InvalidReferenceError, NotFoundError

logger = logging.getLogger(__name__)


def dedupe_key(kind: e.TaskKind, subject: str, subject_id: uuid.UUID) -> str:
    """Return the key that keeps a task of `kind` about one record from being created twice."""
    return f"{kind.value}:{subject}:{subject_id}"


def _customer_name(company: m.Company | None, contact: m.Contact | None) -> str:
    """Return the name of the customer of an order or invoice ("un particular" when unknown)."""
    if company is not None:
        return company.name
    if contact is not None:
        return f"{contact.first_name} {contact.last_name or ''}".strip()
    return "un particular"


def list_tasks(
    session: Session,
    *,
    status: e.TaskStatus | None = e.TaskStatus.PENDING,
    company_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    invoice_id: uuid.UUID | None = None,
    due_until: date | None = None,
    page: int = 1,
    page_size: int = 25,
):
    """Return (tasks, total) matching the filters: overdue and dated first, then undated, oldest first.

    `due_until` hides the tasks due after that day; undated tasks are always kept.
    """
    query = select(m.Task).order_by(m.Task.due_date.asc().nulls_last(), m.Task.created_at, m.Task.id)
    if status:
        query = query.where(m.Task.status == status)
    if company_id:
        query = query.where(m.Task.company_id == company_id)
    if order_id:
        query = query.where(m.Task.order_id == order_id)
    if invoice_id:
        query = query.where(m.Task.invoice_id == invoice_id)
    if due_until:
        query = query.where(or_(m.Task.due_date.is_(None), m.Task.due_date <= due_until))
    return paginate(session, query, page, page_size)


def get_task(session: Session, task_id: uuid.UUID) -> m.Task:
    """Return a task or raise NotFoundError."""
    task = session.get(m.Task, task_id)
    if task is None:
        raise NotFoundError("Tarea no encontrada")
    return task


def _check_subject(
    session: Session, company_id: uuid.UUID | None, contact_id: uuid.UUID | None,
    order_id: uuid.UUID | None, invoice_id: uuid.UUID | None,
) -> uuid.UUID | None:
    """Validate the records a task is about and return its company (taken from them when not given)."""
    if not any((company_id, contact_id, order_id, invoice_id)):
        raise InvalidReferenceError("La tarea debe estar ligada a un cliente, un pedido o una factura")
    if company_id and session.get(m.Company, company_id) is None:
        raise InvalidReferenceError("Empresa no encontrada")
    if contact_id:
        contact = session.get(m.Contact, contact_id)
        if contact is None:
            raise InvalidReferenceError("Contacto no encontrado")
        if company_id and contact.company_id not in (None, company_id):
            raise InvalidReferenceError("El contacto no pertenece a la empresa indicada")
        company_id = company_id or contact.company_id
    if order_id:
        order = session.get(m.Order, order_id)
        if order is None:
            raise InvalidReferenceError("Pedido no encontrado")
        company_id = company_id or order.company_id
    if invoice_id:
        invoice = session.get(m.Invoice, invoice_id)
        if invoice is None:
            raise InvalidReferenceError("Factura no encontrada")
        company_id = company_id or invoice.company_id
    return company_id


def _clean_title(title: str | None) -> str:
    """Return the title without surrounding spaces; raise InvalidReferenceError when nothing is left."""
    title = (title or "").strip()
    if not title:
        raise InvalidReferenceError("La tarea necesita un título")
    return title


def create_task(
    session: Session,
    *,
    title: str,
    kind: e.TaskKind = e.TaskKind.FREE,
    description: str | None = None,
    due_date: date | None = None,
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    invoice_id: uuid.UUID | None = None,
    interaction_id: uuid.UUID | None = None,
    created_by_agent: bool = False,
    dedupe: str | None = None,
) -> m.Task:
    """Create and commit a task; raise ConflictError when one with the same `dedupe` key already exists."""
    title = _clean_title(title)
    company_id = _check_subject(session, company_id, contact_id, order_id, invoice_id)
    if dedupe and session.scalar(select(m.Task.id).where(m.Task.dedupe_key == dedupe).limit(1)):
        raise ConflictError("Esa tarea ya existe")
    task = m.Task(
        kind=kind, title=title, description=description, due_date=due_date, status=e.TaskStatus.PENDING,
        company_id=company_id, contact_id=contact_id, order_id=order_id, invoice_id=invoice_id,
        interaction_id=interaction_id, created_by_agent=created_by_agent, dedupe_key=dedupe,
    )
    session.add(task)
    try:
        session.commit()
    except IntegrityError as exc:  # another process created the same task at the same time
        session.rollback()
        raise ConflictError("Esa tarea ya existe") from exc
    logger.info("Task created: %s (%s)", task.title, task.id)
    return task


def update_task(session: Session, task_id: uuid.UUID, data: s.TaskUpdate) -> m.Task:
    """Apply the fields sent in `data` to a task; description and due date can be emptied, the title cannot."""
    task = get_task(session, task_id)
    changes = data.model_dump(exclude_unset=True)
    if "title" in changes:
        changes["title"] = _clean_title(changes["title"])
    for key, value in changes.items():
        setattr(task, key, value)
    session.commit()
    return task


def _close(task: m.Task, status: e.TaskStatus, reason: e.TaskCloseReason) -> None:
    """Close a task with `status` and `reason`."""
    task.status = status
    task.closed_reason = reason
    task.closed_at = datetime.now().replace(microsecond=0)


def complete_task(session: Session, task_id: uuid.UUID) -> m.Task:
    """Mark a task as done by hand."""
    task = get_task(session, task_id)
    if task.status != e.TaskStatus.PENDING:
        raise ConflictError("La tarea ya está cerrada")
    _close(task, e.TaskStatus.DONE, e.TaskCloseReason.MANUAL)
    session.commit()
    return task


def dismiss_task(session: Session, task_id: uuid.UUID) -> m.Task:
    """Ignore a task: it is closed without being done."""
    task = get_task(session, task_id)
    if task.status != e.TaskStatus.PENDING:
        raise ConflictError("La tarea ya está cerrada")
    _close(task, e.TaskStatus.DISMISSED, e.TaskCloseReason.IGNORED)
    session.commit()
    return task


def reopen_task(session: Session, task_id: uuid.UUID) -> m.Task:
    """Put a closed task back to pending (e.g. marked done by mistake)."""
    task = get_task(session, task_id)
    task.status, task.closed_reason, task.closed_at = e.TaskStatus.PENDING, None, None
    session.commit()
    return task


def _close_automatically(session: Session, kind: e.TaskKind, **subject) -> int:
    """Close the pending tasks of `kind` about `subject` (order_id=... or invoice_id=...); return how many."""
    query = select(m.Task).where(m.Task.kind == kind, m.Task.status == e.TaskStatus.PENDING)
    for column, value in subject.items():
        query = query.where(getattr(m.Task, column) == value)
    tasks = session.scalars(query).unique().all()
    for task in tasks:
        _close(task, e.TaskStatus.DONE, e.TaskCloseReason.AUTOMATIC)
    if tasks:
        session.commit()
        logger.info("Closed %s %s task(s) automatically (%s)", len(tasks), kind.value, subject)
    return len(tasks)


def on_order_status(session: Session, order: m.Order) -> m.Task | None:
    """React to the status of `order`: ask for its invoice once it reaches an invoicing status.

    Nothing happens when the order already has an invoice or a delivery note, or already had the task.
    """
    if order.status not in settings.tasks.invoice_after_statuses:
        return None
    if session.scalar(select(m.Invoice.id).where(m.Invoice.order_id == order.id).limit(1)):
        return None
    if session.scalar(select(m.DeliveryNote.id).where(m.DeliveryNote.order_id == order.id).limit(1)):
        return None
    key = dedupe_key(e.TaskKind.CREATE_INVOICE, "order", order.id)
    if session.scalar(select(m.Task.id).where(m.Task.dedupe_key == key).limit(1)):
        return None
    when = order.requested_delivery_date or order.requested_at.date()
    title = settings.tasks.create_invoice_title.format(
        customer=_customer_name(order.company, order.contact), date=f"{when:%d/%m/%Y}",
    )
    try:
        return create_task(
            session, kind=e.TaskKind.CREATE_INVOICE, title=title, company_id=order.company_id,
            contact_id=order.contact_id, order_id=order.id, dedupe=key,
        )
    except ConflictError:
        return None


def on_invoice_issued(session: Session, invoice: m.Invoice) -> int:
    """Close the "crear_factura" task of the order an invoice was issued for."""
    if invoice.order_id is None:
        return 0
    return _close_automatically(session, e.TaskKind.CREATE_INVOICE, order_id=invoice.order_id)


def on_order_delivered(session: Session, order_id: uuid.UUID) -> int:
    """Close the "crear_factura" task of an order that got a delivery note: it is invoiced from the note."""
    return _close_automatically(session, e.TaskKind.CREATE_INVOICE, order_id=order_id)


def payment_task_title(invoice: m.Invoice) -> str:
    """Return the title of the "registrar_cobro" task of an invoice."""
    contact = invoice.order.contact if invoice.order else None
    return settings.tasks.record_payment_title.format(
        number=invoice.invoice_number, customer=_customer_name(invoice.company, contact),
    )


def on_payment(session: Session, invoice_id: uuid.UUID) -> int:
    """Close the "registrar_cobro" tasks of an invoice once nothing is left to collect."""
    balance = session.get(InvoiceBalance, invoice_id, populate_existing=True)
    if balance is None or balance.outstanding_amount > 0:
        return 0
    return _close_automatically(session, e.TaskKind.RECORD_PAYMENT, invoice_id=invoice_id)
