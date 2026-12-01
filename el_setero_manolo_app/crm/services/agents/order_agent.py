"""Order agent: reads pending voice notes and turns them into orders (or drafts / alerts to review).

The model does one thing: it extracts what the note says (customer, products, quantities, date) as a
validated structure. Everything else is plain code: it looks the customer and products up, decides between
an order, a draft for the user to complete or a flag for review, and writes through the existing services.
When anything is ambiguous the agent must not invent data: it saves a draft or flags the note instead.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .... import enums as e
from .... import models as m
from .... import schemas as s
from ....config import settings
from .. import alerts as alerts_svc
from .. import interactions as interactions_svc
from .. import order_drafts as drafts_svc
from .. import orders as orders_svc
from ..errors import ServiceError
from .llm import LLM, get_llm
from .utils import WEEKDAYS, calendar_hint, match_score, system_actor

logger = logging.getLogger(__name__)

AGENT_NAME = "order_agent"
SCORE_TIE_MARGIN = 0.05  # candidates this close to the best one are considered equally good


def _top_tier(candidates: list[dict]) -> list[dict]:
    """Return the candidates whose score is within SCORE_TIE_MARGIN of the best one (best first)."""
    if not candidates:
        return []
    return [c for c in candidates if c["score"] >= candidates[0]["score"] - SCORE_TIE_MARGIN]


class OrderToolbox:
    """The actions of the order agent (searches and writes), bound to one voice note.

    Each call made through `run` is recorded in `log`, which ends up in AgentExecution.tool_calls.
    """

    def __init__(self, session: Session, interaction: m.Interaction):
        self.session = session
        self.interaction = interaction
        self.order_id: uuid.UUID | None = None
        self.draft_id: uuid.UUID | None = None
        self.flag_reason: str | None = None
        self.log: list[dict] = []

    def run(self, name: str, arguments: dict[str, Any]) -> dict:
        """Execute an action and log it; business errors are returned instead of raised."""
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            result = {"error": f"Herramienta desconocida: {name}"}
        else:
            try:
                result = handler(**arguments)
            except (ServiceError, ValueError, TypeError, KeyError, InvalidOperation) as exc:
                self.session.rollback()
                result = {"error": f"{type(exc).__name__}: {exc}"}
        self.log.append({"tool": name, "arguments": arguments, "result": result})
        return result

    @staticmethod
    def _ranked(scored: list[dict]) -> list[dict]:
        """Keep the candidates above the cutoff, best first, limited to max_candidates."""
        cfg = settings.agents
        kept = [c for c in scored if c["score"] >= cfg.match_cutoff]
        kept.sort(key=lambda c: -c["score"])
        return kept[: cfg.max_candidates]

    def _tool_find_contact(self, name: str) -> dict:
        """Fuzzy search over contacts (person or company name) and companies."""
        scored = []
        # Private customers are left out: the agent never guesses one from a name (see _resolve_customer)
        with_company = select(m.Contact).where(m.Contact.company_id.is_not(None))
        contacts = self.session.scalars(with_company).unique().all()
        for contact in contacts:
            full_name = f"{contact.first_name} {contact.last_name or ''}".strip()
            score = max(match_score(name, full_name), match_score(name, contact.first_name),
                        match_score(name, contact.company.name))
            scored.append({
                "contact_id": str(contact.id), "contact_name": full_name,
                "company_id": str(contact.company_id), "company_name": contact.company.name,
                "score": round(score, 2),
            })
        with_contacts = {c.company_id for c in contacts}
        for company in self.session.scalars(select(m.Company)).unique().all():
            if company.id in with_contacts:
                continue  # already offered through its contacts
            scored.append({
                "contact_id": None, "contact_name": None, "company_id": str(company.id),
                "company_name": company.name, "score": round(match_score(name, company.name), 2),
            })
        candidates = self._ranked(scored)
        top = _top_tier(candidates)
        ambiguous = (
            len({c["company_id"] for c in top}) > 1
            or len({c["contact_id"] for c in top if c["contact_id"]}) > 1
        )
        return {"candidates": candidates, "ambiguous": ambiguous}

    def _tool_find_product(self, name: str) -> dict:
        """Fuzzy search over the active products (name, species and aliases)."""
        scored = []
        for product in self.session.scalars(select(m.Product).where(m.Product.is_active)):
            names = [product.name, product.species, *(product.aliases or [])]
            scored.append({
                "product_id": str(product.id), "name": product.name, "unit": product.base_unit,
                "score": round(max(match_score(name, n) for n in names), 2),
            })
        candidates = self._ranked(scored)
        return {"candidates": candidates, "ambiguous": len(_top_tier(candidates)) > 1}

    def _tool_create_order(self, company_id: str | None, items: list, contact_id: str | None = None,
                           delivery_date: str | None = None) -> dict:
        """Create the order and its lines, attributed to the agent and to the voice note."""
        if self.flag_reason:
            return {"error": "La nota ya está marcada para revisión: no se crea el pedido"}
        if self.draft_id:
            return {"error": "Ya se ha guardado un borrador para esta nota: no se crea el pedido"}
        if self.order_id:
            return {"error": "Ya se ha creado un pedido para esta nota"}
        if not company_id and not self._is_private(uuid.UUID(contact_id) if contact_id else None):
            return {"error": "Falta el cliente del pedido"}
        order = orders_svc.create_order(
            self.session, company_id=uuid.UUID(company_id) if company_id else None,
            contact_id=uuid.UUID(contact_id) if contact_id else None,
            delivery_date=date.fromisoformat(delivery_date) if delivery_date else None,
            items=[{"product_id": uuid.UUID(i["product_id"]), "quantity": Decimal(str(i["quantity"])),
                    "unit": i.get("unit")} for i in items],
            interaction=self.interaction, created_by_agent=True,
        )
        self.order_id = order.id
        return {"order_id": str(order.id), "items": len(order.items)}

    def _known_id(self, model: type, value: str | None) -> uuid.UUID | None:
        """Return the id when it points to an existing record, else None (the user will fill it in)."""
        try:
            record_id = uuid.UUID(str(value)) if value else None
        except ValueError:
            return None
        return record_id if record_id and self.session.get(model, record_id) else None

    def _is_private(self, contact_id: uuid.UUID | None) -> bool:
        """True when the id is of an existing contact without company."""
        contact = self.session.get(m.Contact, contact_id) if contact_id else None
        return contact is not None and contact.company_id is None

    def _tool_save_order_draft(self, items: list, reason: str, company_id: str | None = None,
                               contact_id: str | None = None, delivery_date: str | None = None) -> dict:
        """Save an incomplete order for the user to complete; whatever is not certain stays empty."""
        if self.order_id:
            return {"error": "Ya se ha creado un pedido para esta nota"}
        if self.draft_id:
            return {"error": "Ya se ha guardado un borrador para esta nota"}
        company = self._known_id(m.Company, company_id)
        contact = self._known_id(m.Contact, contact_id)
        if contact and self.session.get(m.Contact, contact).company_id != company:
            contact = None
        lines = []
        for item in items:
            try:
                quantity = Decimal(str(item["quantity"])) if item.get("quantity") is not None else None
            except InvalidOperation:
                quantity = None
            product = self._known_id(m.Product, item.get("product_id"))
            lines.append({
                "product_id": str(product) if product else None, "product_name": item.get("product_name"),
                "quantity": str(quantity) if quantity and quantity > 0 else None, "unit": item.get("unit"),
            })
        try:
            when = date.fromisoformat(delivery_date) if delivery_date else None
        except ValueError:
            when = None
        draft = drafts_svc.create_draft(
            self.session, interaction=self.interaction, reason=reason, company_id=company,
            contact_id=contact, delivery_date=when, items=lines,
        )
        self.draft_id = draft.id
        if company and self.interaction.company_id is None:
            self._link(company, contact)
        return {"draft_id": str(draft.id), "missing": drafts_svc.missing_fields(draft)}

    def _link(self, company_id: uuid.UUID, contact_id: uuid.UUID | None) -> None:
        """Assign the voice note to a company/contact through the interactions service."""
        interactions_svc.update_interaction(
            self.session, self.interaction.id,
            s.InteractionUpdate(company_id=company_id, contact_id=contact_id),
        )

    def _tool_link_interaction(self, company_id: str, contact_id: str | None = None) -> dict:
        """Attach the note to a company/contact."""
        self._link(uuid.UUID(company_id), uuid.UUID(contact_id) if contact_id else None)
        return {"linked": True}

    def _tool_flag_for_review(self, reason: str) -> dict:
        """Record that a human must look at the note, and raise the alert."""
        self.flag_reason = reason
        alerts_svc.create_alert(
            self.session, type=e.AlertType.NOTE_NEEDS_REVIEW, severity=e.AlertSeverity.WARNING,
            message=reason, interaction_id=self.interaction.id, company_id=self.interaction.company_id,
            dedupe_key=f"{e.AlertType.NOTE_NEEDS_REVIEW}:interaction:{self.interaction.id}",
        )
        return {"flagged": True}


@dataclass
class Customer:
    """The customer a note talks about: the ids when it is certain, else why it is not."""

    company_id: str | None = None
    contact_id: str | None = None
    problem: str | None = None  # in Spanish, shown to the user in the draft


def _clean(name: str | None) -> str | None:
    """Return `name` stripped, or None when it is empty."""
    return (name or "").strip() or None


def _describe(candidates: list[dict]) -> str:
    """Return the candidates as readable text ("Alberto García (Restaurante X), Bar Y")."""
    names = {f"{c['contact_name']} ({c['company_name']})" if c["contact_name"] else c["company_name"]
             for c in candidates}
    return ", ".join(sorted(names))


def _pick_customer(toolbox: OrderToolbox, person: str | None, business: str | None) -> Customer:
    """Find the customer from the names said in the note; it is certain only when one candidate fits."""
    if not person and not business:
        return Customer(problem="la nota no dice de qué cliente habla")
    people = _top_tier(toolbox.run("find_contact", {"name": person}).get("candidates", [])) if person else []
    if business:
        companies = _top_tier(toolbox.run("find_contact", {"name": business}).get("candidates", []))
        company_ids = {c["company_id"] for c in companies}
        if not company_ids:
            return Customer(problem=f"no encuentro la empresa «{business}»")
        if len(company_ids) > 1:
            return Customer(problem=f"«{business}» podría ser {_describe(companies)}")
        company_id = company_ids.pop()
        contacts = {c["contact_id"] for c in people if c["company_id"] == company_id and c["contact_id"]}
        return Customer(company_id=company_id, contact_id=contacts.pop() if len(contacts) == 1 else None)
    company_ids = {c["company_id"] for c in people}
    contacts = {c["contact_id"] for c in people if c["contact_id"]}
    if not company_ids:
        return Customer(problem=f"no encuentro a «{person}»")
    if len(company_ids) > 1 or len(contacts) > 1:
        return Customer(problem=f"«{person}» podría ser {_describe(people)}")
    return Customer(company_id=company_ids.pop(), contact_id=contacts.pop() if contacts else None)


def _resolve_customer(toolbox: OrderToolbox, extraction: s.NoteExtraction) -> Customer:
    """Return the customer of the note, taking into account the company the note may already be assigned to."""
    chosen = toolbox.interaction.contact
    if chosen and chosen.company_id is None:
        # The user said who the private customer is: only a business named in the note contradicts it
        business = _clean(extraction.company_name)
        if business and _pick_customer(toolbox, None, business).company_id:
            return Customer(problem=f"la nota está asignada a un particular pero habla de «{business}»")
        return Customer(contact_id=str(chosen.id))
    found = _pick_customer(toolbox, _clean(extraction.contact_name), _clean(extraction.company_name))
    linked = toolbox.interaction.company_id
    if linked and found.company_id and str(linked) != found.company_id:
        return Customer(problem=f"la nota está asignada a {toolbox.interaction.company.name} pero habla de otro cliente")
    if linked and not found.company_id:
        return Customer(company_id=str(linked))
    return found


def _resolve_item(toolbox: OrderToolbox, item: s.ExtractedItem) -> tuple[dict, list[str]]:
    """Return the line (with the product id when certain) and what is missing or doubtful about it."""
    name = item.product_name.strip()
    top = _top_tier(toolbox.run("find_product", {"name": name}).get("candidates", []))
    problems = []
    product_id = None
    if len(top) == 1:
        product_id = top[0]["product_id"]
    elif top:
        problems.append(f"«{name}» podría ser {', '.join(c['name'] for c in top)}")
    else:
        problems.append(f"no encuentro el producto «{name}»")
    quantity = item.quantity if item.quantity and item.quantity > 0 else None
    if quantity is not None and float(quantity).is_integer():
        quantity = int(quantity)  # 5.0 -> 5, so it is stored as "5" and not "5.0"
    if quantity is None:
        problems.append(f"falta la cantidad de «{name}»")
    return {"product_name": name, "product_id": product_id, "quantity": quantity, "unit": item.unit}, problems


def _valid_date(value: str | None) -> str | None:
    """Return `value` when it is a YYYY-MM-DD date, else None."""
    try:
        return date.fromisoformat(value).isoformat() if value else None
    except ValueError:
        return None


def _apply(toolbox: OrderToolbox, extraction: s.NoteExtraction) -> None:
    """Act on what the note says: create the order, save a draft, flag it for review or just link it."""
    if extraction.kind == "unclear" or (extraction.kind == "order" and not extraction.items):
        detail = f": {extraction.summary}" if extraction.summary.strip() else ""
        toolbox.run("flag_for_review", {"reason": f"No queda claro qué pide la nota{detail}"})
        return
    customer = _resolve_customer(toolbox, extraction)
    if extraction.kind == "not_order":
        if customer.company_id:
            toolbox.run("link_interaction", {"company_id": customer.company_id, "contact_id": customer.contact_id})
        return
    lines: list[dict] = []
    problems = [customer.problem] if customer.problem else []
    for item in extraction.items:
        line, line_problems = _resolve_item(toolbox, item)
        lines.append(line)
        problems += line_problems
    delivery = _valid_date(extraction.delivery_date)
    if not problems:
        result = toolbox.run("create_order", {
            "company_id": customer.company_id, "contact_id": customer.contact_id, "delivery_date": delivery,
            "items": [{"product_id": l["product_id"], "quantity": l["quantity"], "unit": l["unit"]} for l in lines],
        })
        if "error" not in result:
            return
        problems.append(f"no se pudo crear el pedido ({result['error']})")
    toolbox.run("save_order_draft", {
        "items": lines, "reason": "Pedido incompleto: " + "; ".join(problems),
        "company_id": customer.company_id, "contact_id": customer.contact_id, "delivery_date": delivery,
    })


def _claim(session: Session, interaction_id: uuid.UUID) -> bool:
    """Atomically move a pending voice note to 'processing'; False if someone else got it first."""
    result = session.execute(
        update(m.Interaction)
        .where(m.Interaction.id == interaction_id,
               m.Interaction.processing_status == e.ProcessingStatus.PENDING,
               m.Interaction.source == e.InteractionSource.VOICE_NOTE)
        .values(processing_status=e.ProcessingStatus.PROCESSING)
    )
    session.commit()
    return result.rowcount == 1


def _system_prompt(today: date) -> str:
    """Return the system prompt with today's date and a calendar of the coming days filled in."""
    cfg = settings.agents.order
    return cfg.system_prompt.format(
        today=today.isoformat(), weekday=WEEKDAYS[today.weekday()],
        calendar=calendar_hint(today, cfg.calendar_days),
    )


def _note_text(interaction: m.Interaction) -> str:
    """Return the user message: the transcript of the voice note."""
    return f"Transcripción de la nota de voz:\n{interaction.transcript}"


def process_interaction(
    session: Session, interaction_id: uuid.UUID, llm: LLM | None = None
) -> m.AgentExecution | None:
    """Run the agent on one pending voice note and return its AgentExecution (None if not claimed).

    The note ends 'procesada' (also when it was flagged for review or left as a draft, with an alert) or 'error'.
    """
    llm = llm or get_llm()  # before claiming: a missing key must not leave the note 'procesando'
    if not _claim(session, interaction_id):
        return None
    interaction = session.get(m.Interaction, interaction_id, populate_existing=True)
    # Pessimistic default: the execution stays 'error' if the process dies half way
    execution = m.AgentExecution(
        agent_name=AGENT_NAME, started_at=datetime.now(), interaction_id=interaction.id,
        input={"transcript": interaction.transcript}, tool_calls=[], status=e.AgentStatus.ERROR,
        model=llm.model,
    )
    session.add(execution)
    session.commit()
    execution_id = execution.id

    toolbox = OrderToolbox(session, interaction)
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    messages: list[dict] = [
        {"role": "system", "content": _system_prompt(date.today())},
        {"role": "user", "content": _note_text(interaction)},
    ]
    try:
        extraction, used = llm.extract(messages, s.NoteExtraction)
        usage.update(used)
        toolbox.log.append({"tool": "extract", "arguments": {}, "result": extraction.model_dump()})
        _apply(toolbox, extraction)
        needs_user = toolbox.flag_reason or toolbox.draft_id
        status = e.AgentStatus.NEEDS_REVIEW if needs_user else e.AgentStatus.SUCCESS
        interaction.processing_status = e.ProcessingStatus.PROCESSED
        output = {"message": extraction.summary, "order_id": str(toolbox.order_id) if toolbox.order_id else None,
                  "draft_id": str(toolbox.draft_id) if toolbox.draft_id else None,
                  "is_order": bool(toolbox.order_id or toolbox.draft_id),
                  "flag_reason": toolbox.flag_reason, "usage": usage}
    except Exception as exc:  # noqa: BLE001 - any failure must leave the note in 'error', not 'procesando'
        logger.exception("Order agent failed on interaction %s", interaction_id)
        session.rollback()
        interaction = session.get(m.Interaction, interaction_id, populate_existing=True)
        interaction.processing_status = e.ProcessingStatus.ERROR
        status = e.AgentStatus.ERROR
        output = {"error": str(exc), "usage": usage}
    execution = session.get(m.AgentExecution, execution_id)
    execution.status, execution.output, execution.tool_calls = status, output, toolbox.log
    execution.finished_at = datetime.now()
    session.commit()
    if status == e.AgentStatus.SUCCESS:  # a flagged note or a draft already has its own alert, and an error is retried
        orders_svc.notify_note_processed(session, session.get(m.Interaction, interaction_id), toolbox.order_id)
    return execution


def release_stale(session: Session) -> int:
    """Free the voice notes stuck in 'procesando' for longer than agents.processing_timeout_minutes.

    The process that claimed them died half way. A note that already produced an order or a draft is
    marked 'procesada' (reprocessing it would duplicate the order); any other goes back to 'pendiente'.
    The execution left open is closed as interrupted. Return how many notes were released.
    """
    cutoff = datetime.now() - timedelta(minutes=settings.agents.processing_timeout_minutes)
    stale = session.scalars(
        select(m.Interaction).where(
            m.Interaction.processing_status == e.ProcessingStatus.PROCESSING,
            m.Interaction.source == e.InteractionSource.VOICE_NOTE,
            m.Interaction.modified_at < cutoff,
        )
    ).unique().all()
    for interaction in stale:
        has_result = session.scalar(
            select(m.Order.id).where(m.Order.source_interaction_id == interaction.id).limit(1)
        ) or session.scalar(select(m.OrderDraft.id).where(m.OrderDraft.interaction_id == interaction.id).limit(1))
        interaction.processing_status = e.ProcessingStatus.PROCESSED if has_result else e.ProcessingStatus.PENDING
        for execution in session.scalars(
            select(m.AgentExecution).where(m.AgentExecution.interaction_id == interaction.id,
                                           m.AgentExecution.finished_at.is_(None))
        ):
            execution.finished_at = datetime.now()
            execution.output = {"error": "Ejecución interrumpida: el proceso terminó antes de acabar la nota"}
        logger.warning("Voice note %s was stuck in 'processing': now %s", interaction.id, interaction.processing_status)
    session.commit()
    return len(stale)


def process_pending(session: Session, llm: LLM | None = None, limit: int | None = None) -> s.OrderAgentRunOut:
    """Process up to `limit` (default agents.batch_size) pending voice notes, oldest first.

    Notes stuck in 'procesando' (see release_stale) are freed first so they are retried or closed.
    """
    llm = llm or get_llm()
    with system_actor():
        release_stale(session)
    ids = session.scalars(
        select(m.Interaction.id)
        .where(m.Interaction.processing_status == e.ProcessingStatus.PENDING,
               m.Interaction.source == e.InteractionSource.VOICE_NOTE)
        .order_by(m.Interaction.occurred_at).limit(limit or settings.agents.batch_size)
    ).all()
    result = s.OrderAgentRunOut(processed=0, orders_created=0, needs_review=0, errors=0)
    with system_actor():
        for interaction_id in ids:
            execution = process_interaction(session, interaction_id, llm)
            if execution is None:
                continue
            result.processed += 1
            result.orders_created += bool(isinstance(execution.output, dict) and execution.output.get("order_id"))
            result.needs_review += execution.status == e.AgentStatus.NEEDS_REVIEW
            result.errors += execution.status == e.AgentStatus.ERROR
    return result
