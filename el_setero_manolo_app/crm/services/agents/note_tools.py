"""Tools of the notes agent: the only things it can read or change in the CRM.

Whoever drives the agent (today a scheduled Claude task through the API, later a worker calling the
Anthropic API) gets the list from `tool_specs` and calls `execute`. Every call:
- is validated with the tool's pydantic model (a wrong input returns an error, nothing is written);
- runs at the tool's level: read, automatic, or proposal (waits in the panel until the user applies it);
- is recorded in agent_action with its input, result, reasoning and the row it created or changed.
There is no tool for invoices, payments, deletions, lots or stock changes: the agent cannot do them.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .... import enums as e
from .... import models as m
from .... import schemas as s
from ....audit import reset_actor, set_actor
from ....config import settings
from ...view_models import InvoiceBalance, LotStock
from .. import company_facts as facts_svc
from .. import companies as companies_svc
from .. import interactions as interactions_svc
from .. import order_drafts as drafts_svc
from .. import orders as orders_svc
from .. import tasks as tasks_svc
from ..errors import ConflictError, InvalidReferenceError, NotFoundError, ServiceError
from .utils import find_customers, find_products, match_score, normalize_text, system_actor

logger = logging.getLogger(__name__)


class Level(StrEnum):
    """What a tool may do by itself."""

    READ = "lectura"
    AUTOMATIC = "automatica"
    PROPOSAL = "propuesta"  # always waits for the user


@dataclass
class ToolContext:
    """What a tool call runs against: the voice note being processed and its agent execution."""

    session: Session
    interaction: m.Interaction
    execution: m.AgentExecution


@dataclass
class Outcome:
    """The result of a tool, plus the row it created or changed (to show and undo it)."""

    result: dict[str, Any]
    target_table: str | None = None
    target_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Tool:
    """A tool: its input model, its level and the function that does the work.

    `needs_confirmation` decides, for an automatic tool, whether this particular call must become a
    proposal instead (e.g. cancelling an order).
    """

    name: str
    description: str
    input_model: type[BaseModel]
    level: Level
    handler: Callable[[ToolContext, Any], Outcome]
    needs_confirmation: Callable[[ToolContext, Any], bool] | None = None


class StrictInput(BaseModel):
    """Base of the tool inputs: unknown fields are an error (a typo must not be silently ignored)."""

    model_config = ConfigDict(extra="forbid")


def _str_ids(**ids: uuid.UUID | None) -> dict[str, str | None]:
    """Return the ids as strings (JSON friendly)."""
    return {key: str(value) if value else None for key, value in ids.items()}


def _value(value: Any) -> Any:
    """Return the stored value of an enum column (it may hold the enum or the plain string)."""
    return getattr(value, "value", value)


def _person(contact: m.Contact | None) -> str | None:
    """Return the full name of a contact."""
    return f"{contact.first_name} {contact.last_name or ''}".strip() if contact else None


# ----------------------------------------------------------------------------- read


class FindCustomerIn(StrictInput):
    """Input of find_customer."""

    text: str = Field(min_length=1, description="Name of the person or the business as said in the note")


def find_customer(ctx: ToolContext, data: FindCustomerIn) -> Outcome:
    """Fuzzy search of customers by person or business name."""
    return Outcome(find_customers(ctx.session, data.text))


class FindProductIn(StrictInput):
    """Input of find_product."""

    text: str = Field(min_length=1, description="Product as said in the note (nicknames and misspellings are fine)")


def find_product(ctx: ToolContext, data: FindProductIn) -> Outcome:
    """Fuzzy search of active products by name, species or alias."""
    return Outcome(find_products(ctx.session, data.text))


class GetStockIn(StrictInput):
    """Input of get_stock."""

    product_id: uuid.UUID


def get_stock(ctx: ToolContext, data: GetStockIn) -> Outcome:
    """Available stock of a product, lot by lot."""
    lots = ctx.session.scalars(
        select(LotStock).where(LotStock.product_id == data.product_id, LotStock.status == "disponible")
        .order_by(LotStock.expiry_date.asc().nulls_last())
    ).all()
    return Outcome({
        "available": str(sum((lot.available_quantity for lot in lots), Decimal(0))),
        "lots": [{"lot_code": lot.lot_code, "available": str(lot.available_quantity),
                  "expiry_date": lot.expiry_date.isoformat() if lot.expiry_date else None} for lot in lots],
    })


class GetCustomerOrdersIn(StrictInput):
    """Input of get_customer_orders."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = Field(default=None, description="Only for a private customer")
    include_closed: bool = Field(default=False, description="Also delivered and cancelled orders")


def get_customer_orders(ctx: ToolContext, data: GetCustomerOrdersIn) -> Outcome:
    """Latest orders of a customer, with their lines (ids included, to change them)."""
    if not data.company_id and not data.contact_id:
        raise InvalidReferenceError("Indica company_id o contact_id")
    query = select(m.Order).order_by(m.Order.requested_at.desc())
    query = query.where(m.Order.company_id == data.company_id) if data.company_id else query.where(
        m.Order.contact_id == data.contact_id, m.Order.company_id.is_(None))
    if not data.include_closed:
        query = query.where(m.Order.status.not_in([e.OrderStatus.DELIVERED, e.OrderStatus.CANCELLED]))
    orders = ctx.session.scalars(query.limit(settings.note_agent.orders_listed)).unique().all()
    invoiced = set(ctx.session.scalars(
        select(m.Invoice.order_id).where(m.Invoice.order_id.in_([o.id for o in orders]))
    ).all()) if orders else set()
    return Outcome({"orders": [{
        "order_id": str(o.id), "status": _value(o.status),
        "requested_at": o.requested_at.date().isoformat(),
        "delivery_date": o.requested_delivery_date.isoformat() if o.requested_delivery_date else None,
        "invoiced": o.id in invoiced,
        "lines": [{"line_id": str(i.id), "product_id": str(i.product_id), "product": i.product.label,
                   "quantity": str(i.quantity), "unit": i.unit} for i in o.items],
    } for o in orders]})


class GetPendingInvoicesIn(StrictInput):
    """Input of get_pending_invoices."""

    company_id: uuid.UUID


def get_pending_invoices(ctx: ToolContext, data: GetPendingInvoicesIn) -> Outcome:
    """Invoices of a company with something left to collect."""
    rows = ctx.session.scalars(
        select(InvoiceBalance).where(InvoiceBalance.company_id == data.company_id, InvoiceBalance.outstanding_amount > 0)
        .order_by(InvoiceBalance.issue_date)
    ).all()
    return Outcome({"invoices": [{
        "invoice_id": str(r.invoice_id), "number": r.invoice_number, "order_id": str(r.order_id) if r.order_id else None,
        "issue_date": r.issue_date.isoformat() if r.issue_date else None,
        "outstanding": str(r.outstanding_amount), "status": r.status,
    } for r in rows]})


class GetCustomerProfileIn(StrictInput):
    """Input of get_customer_profile."""

    company_id: uuid.UUID


def get_customer_profile(ctx: ToolContext, data: GetCustomerProfileIn) -> Outcome:
    """What the CRM knows about a company: facts, recent interactions (incidents marked) and open tasks.

    Phones and emails are left out: the agent does not need them.
    """
    company = companies_svc.get_company(ctx.session, data.company_id)
    cfg = settings.note_agent
    interactions = ctx.session.scalars(
        select(m.Interaction).where(m.Interaction.company_id == company.id, m.Interaction.id != ctx.interaction.id)
        .order_by(m.Interaction.occurred_at.desc()).limit(cfg.profile_interactions)
    ).unique().all()
    tasks, _ = tasks_svc.list_tasks(ctx.session, company_id=company.id, page_size=cfg.profile_tasks)
    return Outcome({
        "company_id": str(company.id), "name": company.name, "types": company.type, "city": company.city,
        "customer_status": _value(company.customer_status),
        "pending_review": company.pending_review,
        "summary": company.agent_summary,
        "contacts": [{"contact_id": str(c.id), "name": _person(c), "position": c.position} for c in company.contacts],
        "facts": [{"fact_id": str(f.id), "topic": f.topic, "text": f.text}
                  for f in facts_svc.list_facts(ctx.session, company.id)],
        "known_topics": facts_svc.known_topics(ctx.session),
        "recent_interactions": [{
            "date": i.occurred_at.date().isoformat(), "type": _value(i.type), "summary": i.summary,
            "is_incident": i.is_incident,
        } for i in interactions],
        "open_tasks": [{"task_id": str(t.id), "title": t.title, "due_date": t.due_date.isoformat() if t.due_date else None}
                       for t in tasks],
    })


# ----------------------------------------------------------------------- interaction


class RecordInteractionIn(StrictInput):
    """Input of record_interaction."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    type: e.InteractionType
    direction: e.Direction | None = Field(default=None, description="Saliente if the user called/visited, Entrante if the customer did")
    occurred_at: datetime | None = Field(default=None, description="When it happened, if the note says it (else the recording time)")
    summary: str = Field(min_length=1, description="One or two sentences in Spanish")
    notes: str | None = Field(default=None, description="Other details worth keeping")
    is_incident: bool = Field(default=False, description="True for a complaint or problem (bad product, late delivery...)")


def record_interaction(ctx: ToolContext, data: RecordInteractionIn) -> Outcome:
    """Fill in the voice note itself as an interaction: who, type, direction, date and summary.

    An interaction typed by hand keeps what the user wrote: only the incident mark is applied.
    """
    if ctx.interaction.source == e.InteractionSource.MANUAL:
        ctx.interaction.is_incident = data.is_incident
        ctx.session.commit()
        return Outcome({"interaction_id": str(ctx.interaction.id), "is_incident": data.is_incident,
                        "note": "Interacción escrita a mano: solo se ha marcado la incidencia, el resto no se cambia"},
                       "interaction", ctx.interaction.id)
    changes = data.model_dump(exclude_unset=True, exclude={"is_incident"})
    if data.occurred_at is None:
        changes.pop("occurred_at", None)
    interaction = interactions_svc.update_interaction(ctx.session, ctx.interaction.id, s.InteractionUpdate(**changes))
    interaction.is_incident = data.is_incident
    ctx.session.commit()
    return Outcome({"interaction_id": str(interaction.id), "is_incident": interaction.is_incident},
                   "interaction", interaction.id)


# ---------------------------------------------------------------------------- customers


class CreateCompanyIn(StrictInput):
    """Input of create_company."""

    name: str = Field(min_length=1, max_length=200)
    company_types: list[e.CompanyType] = Field(default_factory=list)
    city: str | None = None
    address: str | None = None
    phone: str | None = Field(default=None, max_length=20)
    customer_status: e.CustomerStatus = e.CustomerStatus.CONTACTED


def create_company(ctx: ToolContext, data: CreateCompanyIn) -> Outcome:
    """Create a new customer, marked for review; refused when a similar one already exists."""
    companies = ctx.session.scalars(select(m.Company)).unique().all()
    similar = sorted({c.name for c in companies if match_score(data.name, c.name) >= settings.agents.match_cutoff})
    if similar:
        names = ", ".join(similar)
        raise ConflictError(f"Ya existe un cliente parecido ({names}): úsalo o pregunta a Laura")
    company = companies_svc.create_pending_company(
        ctx.session, name=data.name, company_types=data.company_types, city=data.city,
        address=data.address, phone=data.phone, customer_status=data.customer_status,
    )
    return Outcome({"company_id": str(company.id), "pending_review": True}, "company", company.id)


class CreateContactIn(StrictInput):
    """Input of create_contact."""

    company_id: uuid.UUID
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    position: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)


def create_contact(ctx: ToolContext, data: CreateContactIn) -> Outcome:
    """Add a person to a company, marked for review."""
    contact = companies_svc.create_contact(ctx.session, s.ContactIn(**data.model_dump()))
    contact.pending_review = True
    ctx.session.commit()
    return Outcome({"contact_id": str(contact.id), "pending_review": True}, "contact", contact.id)


class SetCustomerStatusIn(StrictInput):
    """Input of set_customer_status."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = Field(default=None, description="Only for a private customer")
    status: e.CustomerStatus


def set_customer_status(ctx: ToolContext, data: SetCustomerStatusIn) -> Outcome:
    """Move a customer along the funnel (the change history is kept automatically)."""
    if data.company_id:
        companies_svc.set_customer_status(ctx.session, data.company_id, data.status)
        return Outcome({"status": data.status.value}, "company", data.company_id)
    if data.contact_id:
        companies_svc.set_contact_status(ctx.session, data.contact_id, data.status)
        return Outcome({"status": data.status.value}, "contact", data.contact_id)
    raise InvalidReferenceError("Indica company_id o contact_id")


class UpdateContactDetailsIn(StrictInput):
    """Input of update_contact_details."""

    contact_id: uuid.UUID
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=200)
    position: str | None = Field(default=None, max_length=100)


def update_contact_details(ctx: ToolContext, data: UpdateContactDetailsIn) -> Outcome:
    """Change the phone, email or position of a contact (personal data: always confirmed by the user)."""
    changes = data.model_dump(exclude_unset=True, exclude={"contact_id"})
    if not changes:
        raise InvalidReferenceError("No hay nada que cambiar")
    companies_svc.update_contact(ctx.session, data.contact_id, s.ContactUpdate(**changes))
    return Outcome({"updated": sorted(changes)}, "contact", data.contact_id)


# ------------------------------------------------------------------------------- facts


class UpdateSummaryIn(StrictInput):
    """Input of update_summary."""

    company_id: uuid.UUID
    summary: str = Field(min_length=1, description="Two or three short lines in Spanish: how the customer is going, "
                                                    "what they buy, what is pending. The whole summary, not only what changed")


def update_summary(ctx: ToolContext, data: UpdateSummaryIn) -> Outcome:
    """Rewrite the automatic summary of a company (the user's own description is never touched)."""
    limit = settings.note_agent.summary_max_chars
    text = " ".join(data.summary.split())
    if len(text) > limit:
        raise ValueError(f"El resumen es demasiado largo ({len(text)} caracteres, máximo {limit}): acórtalo")
    company = companies_svc.get_company(ctx.session, data.company_id)
    company.agent_summary = text
    company.agent_summary_at = datetime.now().replace(microsecond=0)
    ctx.session.commit()
    return Outcome({"company_id": str(company.id), "summary": text}, "company", company.id)


class AddFactIn(StrictInput):
    """Input of add_fact."""

    company_id: uuid.UUID
    topic: str = Field(min_length=1, max_length=100, description="Reuse one of known_topics when it fits")
    text: str = Field(min_length=1, description="A lasting fact about the customer, short")


def add_fact(ctx: ToolContext, data: AddFactIn) -> Outcome:
    """Add a lasting fact to the "Lo que hay que saber" block of a company."""
    fact = facts_svc.add_fact(ctx.session, data.company_id, data.topic, data.text,
                              source_interaction_id=ctx.interaction.id, created_by_agent=True)
    return Outcome({"fact_id": str(fact.id), "topic": fact.topic}, "company_fact", fact.id)


class ReplaceFactIn(StrictInput):
    """Input of replace_fact."""

    fact_id: uuid.UUID
    text: str = Field(min_length=1)


def replace_fact(ctx: ToolContext, data: ReplaceFactIn) -> Outcome:
    """Replace a fact that changed (the old one is archived, not lost)."""
    fact = facts_svc.replace_fact(ctx.session, data.fact_id, data.text,
                                  source_interaction_id=ctx.interaction.id, created_by_agent=True)
    return Outcome({"fact_id": str(fact.id), "replaced": str(data.fact_id)}, "company_fact", fact.id)


class ArchiveFactIn(StrictInput):
    """Input of archive_fact."""

    fact_id: uuid.UUID


def archive_fact(ctx: ToolContext, data: ArchiveFactIn) -> Outcome:
    """Archive a fact that is no longer true."""
    facts_svc.archive_fact(ctx.session, data.fact_id)
    return Outcome({"archived": str(data.fact_id)}, "company_fact", data.fact_id)


# ------------------------------------------------------------------------------ orders


class OrderLineIn(StrictInput):
    """A line of an order."""

    product_id: uuid.UUID
    quantity: Decimal = Field(gt=0, description="In kilograms unless another unit is said")
    unit: str | None = None
    agreed_unit_price_after_tax: Decimal | None = Field(default=None, ge=0, description="Only if the note says the price")
    price_said_in_note: str | None = Field(default=None, description="The exact words of the note with the price")


def _check_prices(ctx: ToolContext, lines: list[OrderLineIn]) -> None:
    """Refuse a price that is not literally in the transcript of the note."""
    transcript = normalize_text(ctx.interaction.transcript)
    for line in lines:
        if line.agreed_unit_price_after_tax is None:
            continue
        quote = normalize_text(line.price_said_in_note)
        if not quote or quote not in transcript:
            raise InvalidReferenceError("Un precio solo se pone si la nota lo dice: copia sus palabras en price_said_in_note")


class CreateOrderIn(StrictInput):
    """Input of create_order."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    delivery_date: date | None = None
    lines: list[OrderLineIn] = Field(min_length=1)
    notes: str | None = None


def create_order(ctx: ToolContext, data: CreateOrderIn) -> Outcome:
    """Create an order when customer, products and quantities are all certain."""
    _check_prices(ctx, data.lines)
    order = orders_svc.create_order(
        ctx.session, company_id=data.company_id, contact_id=data.contact_id, delivery_date=data.delivery_date,
        items=[line.model_dump(exclude={"price_said_in_note"}) for line in data.lines],
        interaction=ctx.interaction, created_by_agent=True, notes=data.notes,
    )
    return Outcome({"order_id": str(order.id), "lines": len(order.items)}, "orders", order.id)


class DraftLineIn(StrictInput):
    """A line of an order draft: whatever is not certain stays empty."""

    product_name: str = Field(min_length=1, description="As said in the note")
    product_id: uuid.UUID | None = None
    quantity: Decimal | None = Field(default=None, gt=0)
    unit: str | None = None


class SaveOrderDraftIn(StrictInput):
    """Input of save_order_draft."""

    reason: str = Field(min_length=1, description="What is missing or doubtful, in Spanish")
    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    delivery_date: date | None = None
    lines: list[DraftLineIn] = Field(default_factory=list)


def save_order_draft(ctx: ToolContext, data: SaveOrderDraftIn) -> Outcome:
    """Save an incomplete order for the user to complete."""
    draft = drafts_svc.create_draft(
        ctx.session, interaction=ctx.interaction, reason=data.reason, company_id=data.company_id,
        contact_id=data.contact_id, delivery_date=data.delivery_date,
        items=[{"product_id": str(line.product_id) if line.product_id else None, "product_name": line.product_name,
                "quantity": str(line.quantity) if line.quantity else None, "unit": line.unit} for line in data.lines],
    )
    return Outcome({"draft_id": str(draft.id), "missing": drafts_svc.missing_fields(draft)}, "order_draft", draft.id)


class SetOrderStatusIn(StrictInput):
    """Input of set_order_status."""

    order_id: uuid.UUID
    status: e.OrderStatus


def set_order_status(ctx: ToolContext, data: SetOrderStatusIn) -> Outcome:
    """Change the status of an order (Entregado also creates the "crear factura" task)."""
    order = orders_svc.update_order(ctx.session, data.order_id, s.OrderUpdate(status=data.status))
    return Outcome({"order_id": str(order.id), "status": _value(order.status)}, "orders", order.id)


def _status_needs_confirmation(ctx: ToolContext, data: SetOrderStatusIn) -> bool:
    """Statuses outside [note_agent] auto_order_statuses (e.g. Cancelado) wait for the user."""
    return data.status.value not in settings.note_agent.auto_order_statuses


class OrderItemChangeIn(OrderLineIn):
    """A line of the new list of lines of an order: with line_id it changes that line."""

    line_id: uuid.UUID | None = None


class UpdateOrderLinesIn(StrictInput):
    """Input of update_order_lines."""

    order_id: uuid.UUID
    lines: list[OrderItemChangeIn] = Field(min_length=1, description="The FULL list: lines left out are removed")


def update_order_lines(ctx: ToolContext, data: UpdateOrderLinesIn) -> Outcome:
    """Replace the lines of an order (add, change or remove products and quantities)."""
    _check_prices(ctx, data.lines)
    items = []
    for line in data.lines:
        values = {"id": line.line_id, "product_id": line.product_id, "quantity": line.quantity, "unit": line.unit}
        if line.agreed_unit_price_after_tax is not None:
            values["agreed_unit_price_after_tax"] = line.agreed_unit_price_after_tax
        items.append(s.OrderItemIn(**values))
    order = orders_svc.update_order(ctx.session, data.order_id, s.OrderUpdate(items=items))
    return Outcome({"order_id": str(order.id), "lines": len(order.items)}, "orders", order.id)


def _lines_need_confirmation(ctx: ToolContext, data: UpdateOrderLinesIn) -> bool:
    """An order past [note_agent] editable_order_status is changed only with the user's confirmation."""
    order = orders_svc.get_order(ctx.session, data.order_id)
    return _value(order.status) != settings.note_agent.editable_order_status


# ------------------------------------------------------------------------------- tasks


class CreateTaskIn(StrictInput):
    """Input of create_task."""

    title: str = Field(min_length=1, max_length=300, description="What to do, in Spanish (\"Llamar a Marta\")")
    kind: e.TaskKind = e.TaskKind.FOLLOW_UP
    due_date: date | None = None
    description: str | None = None
    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = Field(default=None, description="Required for crear_factura")
    invoice_id: uuid.UUID | None = Field(default=None, description="Required for registrar_cobro")


def create_task(ctx: ToolContext, data: CreateTaskIn) -> Outcome:
    """Create a task tied to a customer, an order or an invoice."""
    dedupe = None
    if data.kind == e.TaskKind.CREATE_INVOICE:
        if not data.order_id:
            raise InvalidReferenceError("Una tarea crear_factura necesita order_id")
        dedupe = tasks_svc.dedupe_key(data.kind, "order", data.order_id)
    elif data.kind == e.TaskKind.RECORD_PAYMENT:
        if not data.invoice_id:
            raise InvalidReferenceError("Una tarea registrar_cobro necesita invoice_id")
        dedupe = tasks_svc.dedupe_key(data.kind, "invoice", data.invoice_id)
    task = tasks_svc.create_task(
        ctx.session, title=data.title, kind=data.kind, description=data.description, due_date=data.due_date,
        company_id=data.company_id, contact_id=data.contact_id, order_id=data.order_id, invoice_id=data.invoice_id,
        interaction_id=ctx.interaction.id, created_by_agent=True, dedupe=dedupe,
    )
    return Outcome({"task_id": str(task.id)}, "task", task.id)


class CloseTaskIn(StrictInput):
    """Input of close_task."""

    task_id: uuid.UUID


def close_task(ctx: ToolContext, data: CloseTaskIn) -> Outcome:
    """Mark a task as done because the note says it is done."""
    tasks_svc.complete_task(ctx.session, data.task_id)
    return Outcome({"task_id": str(data.task_id), "status": e.TaskStatus.DONE.value}, "task", data.task_id)


# --------------------------------------------------------------------------- question


class AskUserIn(StrictInput):
    """Input of ask_user."""

    question: str = Field(min_length=1, description="Short question in Spanish")
    options: list[str] = Field(default_factory=list, description="Possible answers, if there are clear ones")


def ask_user(ctx: ToolContext, data: AskUserIn) -> Outcome:
    """Ask Laura something the note does not make clear; the note waits for her answer."""
    if ctx.interaction.agent_question and ctx.interaction.agent_answer is None:
        raise ConflictError("Ya hay una pregunta pendiente para esta nota")
    ctx.interaction.agent_question = {"question": data.question, "options": data.options}
    ctx.interaction.agent_answer = None
    ctx.session.commit()
    return Outcome({"asked": True}, "interaction", ctx.interaction.id)


# ------------------------------------------------------------------------------ registry


TOOLS: dict[str, Tool] = {tool.name: tool for tool in [
    Tool("find_customer", "Busca clientes (empresa o persona) por nombre aproximado. Úsala SIEMPRE antes de crear uno.",
         FindCustomerIn, Level.READ, find_customer),
    Tool("find_product", "Busca productos por nombre, especie o alias.", FindProductIn, Level.READ, find_product),
    Tool("get_stock", "Stock disponible de un producto.", GetStockIn, Level.READ, get_stock),
    Tool("get_customer_orders", "Pedidos recientes de un cliente con sus líneas.", GetCustomerOrdersIn, Level.READ,
         get_customer_orders),
    Tool("get_pending_invoices", "Facturas de una empresa pendientes de cobro.", GetPendingInvoicesIn, Level.READ,
         get_pending_invoices),
    Tool("get_customer_profile", "Lo que se sabe de una empresa: datos, interacciones recientes, incidencias y tareas.",
         GetCustomerProfileIn, Level.READ, get_customer_profile),
    Tool("record_interaction", "Rellena la propia nota como interacción (cliente, tipo, dirección, fecha, resumen).",
         RecordInteractionIn, Level.AUTOMATIC, record_interaction),
    Tool("create_company", "Crea un cliente nuevo, marcado por revisar.", CreateCompanyIn, Level.AUTOMATIC, create_company),
    Tool("create_contact", "Añade una persona a una empresa, marcada por revisar.", CreateContactIn, Level.AUTOMATIC,
         create_contact),
    Tool("set_customer_status", "Cambia el estado del cliente en el embudo.", SetCustomerStatusIn, Level.AUTOMATIC,
         set_customer_status),
    Tool("update_contact_details", "Propone cambiar teléfono, email o cargo de un contacto.", UpdateContactDetailsIn,
         Level.PROPOSAL, update_contact_details),
    Tool("update_summary", "Reescribe el resumen automático de la empresa (2-3 líneas) cuando la nota cambia algo de él.",
         UpdateSummaryIn, Level.AUTOMATIC, update_summary),
    Tool("add_fact", "Añade un dato duradero a «Lo que hay que saber» de una empresa.", AddFactIn, Level.AUTOMATIC, add_fact),
    Tool("replace_fact", "Sustituye un dato que ha cambiado.", ReplaceFactIn, Level.AUTOMATIC, replace_fact),
    Tool("archive_fact", "Archiva un dato que ya no es cierto.", ArchiveFactIn, Level.AUTOMATIC, archive_fact),
    Tool("create_order", "Crea un pedido cuando cliente, productos y cantidades son seguros.", CreateOrderIn,
         Level.AUTOMATIC, create_order),
    Tool("save_order_draft", "Guarda un pedido incompleto para que Laura lo complete.", SaveOrderDraftIn,
         Level.AUTOMATIC, save_order_draft),
    Tool("set_order_status", "Cambia el estado de un pedido.", SetOrderStatusIn, Level.AUTOMATIC, set_order_status,
         _status_needs_confirmation),
    Tool("update_order_lines", "Cambia las líneas de un pedido (lista completa).", UpdateOrderLinesIn, Level.AUTOMATIC,
         update_order_lines, _lines_need_confirmation),
    Tool("create_task", "Crea una tarea ligada a un cliente, pedido o factura.", CreateTaskIn, Level.AUTOMATIC, create_task),
    Tool("close_task", "Marca una tarea como hecha.", CloseTaskIn, Level.AUTOMATIC, close_task),
    Tool("ask_user", "Pregunta a Laura cuando hay dudas; la nota espera su respuesta.", AskUserIn, Level.AUTOMATIC,
         ask_user),
]}

# Errors a tool may hit that are the agent's to handle (it gets them back as {"error": ...})
EXPECTED_ERRORS = (ServiceError, ValueError, KeyError)


def tool_specs() -> list[dict[str, Any]]:
    """Return every tool with its description, level and JSON input schema (what the agent reads)."""
    return [{"name": t.name, "description": t.description, "level": t.level.value,
             "input_schema": t.input_model.model_json_schema()} for t in TOOLS.values()]


def _is_dry_run(execution: m.AgentExecution) -> bool:
    """True when the execution only records what it would do."""
    return bool((execution.input or {}).get("dry_run"))


def _log(session: Session, execution: m.AgentExecution, tool: str, raw: dict, outcome: Outcome | None,
         result: dict, reasoning: str | None, dry_run: bool) -> m.AgentAction:
    """Record one tool call in agent_action."""
    action = m.AgentAction(
        execution_id=execution.id, interaction_id=execution.interaction_id, tool=tool, input=raw, result=result,
        reasoning=reasoning, dry_run=dry_run,
        target_table=outcome.target_table if outcome else None, target_id=outcome.target_id if outcome else None,
    )
    session.add(action)
    session.commit()
    return action


def _check_execution(session: Session, execution_id: uuid.UUID) -> tuple[m.AgentExecution, m.Interaction]:
    """Return the open execution of the notes agent and its note, which must still be 'procesando'."""
    execution = session.get(m.AgentExecution, execution_id)
    if execution is None or execution.agent_name != settings.note_agent.agent_name:
        raise NotFoundError("Ejecución del agente de notas no encontrada")
    if execution.finished_at is not None:
        raise ConflictError("Esta ejecución ya ha terminado")
    interaction = session.get(m.Interaction, execution.interaction_id, populate_existing=True)
    if interaction is None or interaction.processing_status != e.ProcessingStatus.PROCESSING:
        raise ConflictError("La nota no está en proceso")
    return execution, interaction


def execute(
    session: Session, execution_id: uuid.UUID, tool_name: str, raw_input: dict | None,
    reasoning: str | None = None,
) -> dict[str, Any]:
    """Run one tool call of the notes agent and return its result; problems come back as {"error": ...}.

    Raises only when the execution itself is not valid (unknown, finished, or its note not in process).
    """
    execution, interaction = _check_execution(session, execution_id)
    raw = raw_input or {}
    dry_run = _is_dry_run(execution)
    calls = session.scalar(select(func.count()).select_from(m.AgentAction).where(m.AgentAction.execution_id == execution.id))
    tool = TOOLS.get(tool_name)
    if calls >= settings.note_agent.max_tool_calls_per_note:
        result = {"error": "Se ha alcanzado el máximo de acciones para esta nota: termina o pregunta a Laura"}
        _log(session, execution, tool_name, raw, None, result, reasoning, dry_run)
        return result
    if tool is None:
        result = {"error": f"Herramienta desconocida: {tool_name}"}
        _log(session, execution, tool_name, raw, None, result, reasoning, dry_run)
        return result
    try:
        data = tool.input_model.model_validate(raw)
    except ValidationError as exc:
        result = {"error": "Datos no válidos", "details": exc.errors(include_url=False, include_context=False)}
        _log(session, execution, tool_name, raw, None, result, reasoning, dry_run)
        return result
    ctx = ToolContext(session, interaction, execution)
    outcome = None
    with system_actor():
        try:
            proposal = tool.level == Level.PROPOSAL or (
                tool.needs_confirmation is not None and tool.needs_confirmation(ctx, data))
            if proposal:
                result = _propose(ctx, tool, data, reasoning, dry_run)
            elif dry_run and tool.level != Level.READ:
                result = {"dry_run": True, "would_run": tool.name, "input": data.model_dump(mode="json")}
            else:
                outcome = tool.handler(ctx, data)
                result = outcome.result
        except EXPECTED_ERRORS as exc:
            session.rollback()
            outcome, result = None, {"error": str(exc)}
        _log(session, execution, tool_name, raw, outcome, result, reasoning, dry_run)
    return result


def _propose(ctx: ToolContext, tool: Tool, data: BaseModel, reasoning: str | None, dry_run: bool) -> dict[str, Any]:
    """Save the call as a proposal for the user instead of running it."""
    if dry_run:
        return {"dry_run": True, "would_propose": tool.name, "input": data.model_dump(mode="json")}
    proposal = m.AgentProposal(
        execution_id=ctx.execution.id, interaction_id=ctx.interaction.id, tool=tool.name,
        input=data.model_dump(mode="json"), reasoning=reasoning, status=e.ProposalStatus.PENDING,
    )
    ctx.session.add(proposal)
    ctx.session.commit()
    return {"proposal_id": str(proposal.id), "status": "pendiente de que Laura la confirme"}


def _pending_proposal(session: Session, proposal_id: uuid.UUID) -> m.AgentProposal:
    """Return a proposal that is still waiting for the user."""
    proposal = session.get(m.AgentProposal, proposal_id)
    if proposal is None:
        raise NotFoundError("Propuesta no encontrada")
    if proposal.status != e.ProposalStatus.PENDING:
        raise ConflictError("La propuesta ya está resuelta")
    return proposal


def apply_proposal(session: Session, proposal_id: uuid.UUID, user: str) -> m.AgentProposal:
    """Run a proposal as `user` (who confirmed it) and record it in agent_action."""
    proposal = _pending_proposal(session, proposal_id)
    tool = TOOLS[proposal.tool]
    execution = session.get(m.AgentExecution, proposal.execution_id)
    interaction = session.get(m.Interaction, proposal.interaction_id)
    data = tool.input_model.model_validate(proposal.input)
    token = set_actor(user)
    try:
        outcome = tool.handler(ToolContext(session, interaction, execution), data)
    finally:
        reset_actor(token)
    proposal.status, proposal.resolved_at, proposal.resolved_by = e.ProposalStatus.APPLIED, datetime.now(), user
    session.commit()
    _log(session, execution, proposal.tool, proposal.input, outcome, outcome.result,
         f"Propuesta aplicada por {user}", dry_run=False)
    return proposal


def discard_proposal(session: Session, proposal_id: uuid.UUID, user: str) -> m.AgentProposal:
    """Discard a proposal: nothing is changed."""
    proposal = _pending_proposal(session, proposal_id)
    proposal.status, proposal.resolved_at, proposal.resolved_by = e.ProposalStatus.DISCARDED, datetime.now(), user
    session.commit()
    return proposal


# --------------------------------------------------------------------- user side


def _order_label(session: Session, order_id: str | None) -> str:
    """Return "el pedido de <cliente> del <fecha>" for a proposal text."""
    order = session.get(m.Order, uuid.UUID(order_id)) if order_id else None
    if order is None:
        return "un pedido"
    customer = order.company.name if order.company else _person(order.contact) or "un particular"
    return f"el pedido de {customer} del {order.requested_at:%d/%m/%Y}"


def describe_proposal(session: Session, proposal: m.AgentProposal) -> str:
    """Return a readable Spanish sentence of what a proposal would do."""
    data = proposal.input or {}
    if proposal.tool == "set_order_status":
        return f"Cambiar {_order_label(session, data.get('order_id'))} a «{data.get('status')}»"
    if proposal.tool == "update_order_lines":
        names = {}
        for line in data.get("lines", []):
            product = session.get(m.Product, uuid.UUID(line["product_id"]))
            names[line["product_id"]] = f"{line['quantity']} {line.get('unit') or 'kg'} de {product.label if product else '?'}"
        return f"Cambiar las líneas de {_order_label(session, data.get('order_id'))}: {', '.join(names.values())}"
    if proposal.tool == "update_contact_details":
        contact = session.get(m.Contact, uuid.UUID(data["contact_id"])) if data.get("contact_id") else None
        labels = {"phone": "teléfono", "email": "email", "position": "cargo"}
        changes = ", ".join(f"{labels[k]}: {v}" for k, v in data.items() if k in labels and v)
        return f"Actualizar los datos de {_person(contact) or 'un contacto'} ({changes})"
    return f"{proposal.tool}: {data}"


def list_proposals(session: Session, status: e.ProposalStatus | None = e.ProposalStatus.PENDING) -> list[s.AgentProposalOut]:
    """Return the proposals (pending ones by default), oldest first, with their readable description."""
    query = select(m.AgentProposal).order_by(m.AgentProposal.created_at)
    if status:
        query = query.where(m.AgentProposal.status == status)
    return [s.AgentProposalOut.model_validate(p).model_copy(update={"description": describe_proposal(session, p)})
            for p in session.scalars(query)]


def list_actions(session: Session, interaction_id: uuid.UUID) -> list[m.AgentAction]:
    """Return what the notes agent did with a note (real runs only), oldest first."""
    return list(session.scalars(
        select(m.AgentAction).where(m.AgentAction.interaction_id == interaction_id, m.AgentAction.dry_run.is_(False))
        .order_by(m.AgentAction.created_at)
    ))
