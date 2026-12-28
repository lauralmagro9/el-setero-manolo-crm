"""Esquema de la base de datos de El Setero Manolo (ver El_Setero_Manolo_Data_Model_v2.xlsx).

Solo se guardan datos "de verdad". Todo lo calculado (stock disponible, costes medios,
precios sugeridos, márgenes, saldo de facturas) vive en las vistas de views.py.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    false,
    text,
)
from sqlalchemy import inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, with_loader_criteria

from . import enums as e
from .audit import current_actor
from .config import settings
from .utils import enum_column, pk_column

QTY = Numeric(12, 3)  # cantidades (kg, etc.)
MONEY = Numeric(12, 4)  # precios y costes unitarios
PCT = Numeric(5, 4)  # porcentajes como fracción: 0.1000 = 10 %


def _now() -> datetime:
    """Current local time, as the other (naive) datetime columns store it."""
    return datetime.now()


class AuditMixin:
    """Columns every table has: who created the row and when, when it last changed, soft delete.

    `created_by` is the email of the logged-in user (or the default actor for scripts and agents).
    A deleted row keeps existing in the database with `deleted_at` set and disappears from every
    ORM query (see the filter at the end of the file).
    """

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    modified_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    created_by: Mapped[str] = mapped_column(String(100))  # filled by the before_insert listener
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    deleted_by: Mapped[str | None] = mapped_column(String(100))


class Base(AuditMixin, DeclarativeBase):
    """Declarative base for all tables: they all inherit the audit and soft-delete columns."""


@event.listens_for(Base, "before_insert", propagate=True)
def _fill_created_by(mapper, connection, target) -> None:
    """Record the author of every new row, whatever code inserts it."""
    if not target.created_by:
        target.created_by = current_actor()


# Soft delete: rows with deleted_at set are invisible to every ORM select (also in relationships
# and sub-queries). Pass execution_options(include_deleted=True) to see them.
@event.listens_for(Session, "do_orm_execute")
def _hide_deleted(state) -> None:
    """Add `deleted_at IS NULL` to every ORM SELECT unless the query asks for deleted rows."""
    if state.is_select and not state.execution_options.get("include_deleted", False):
        state.statement = state.statement.options(
            with_loader_criteria(Base, lambda cls: cls.deleted_at.is_(None), include_aliases=True)
        )


# --------------------------------------------------------------------------- CRM


class Company(Base):
    """A business that is a customer, a supplier, or both."""

    __tablename__ = "company"
    __table_args__ = (Index("uq_company_tax_id", "tax_id", unique=True, postgresql_where=text("deleted_at IS NULL")),)

    id: Mapped[uuid.UUID] = pk_column()
    name: Mapped[str] = mapped_column(String(200))
    # Fiscal NIF/CIF: the one printed on invoices
    tax_id: Mapped[str | None] = mapped_column(String(30))
    # Unique number of the company's own series of REAGP receipts (assigned on the first one)
    receipt_series: Mapped[int | None] = mapped_column(unique=True)
    # Billing data printed on invoices; it differs from the trade name when the business is a
    # self-employed person (the owner's name and address go on the invoice)
    billing_name: Mapped[str | None] = mapped_column(String(200))
    billing_address: Mapped[str | None] = mapped_column(String(300))
    website: Mapped[str | None] = mapped_column(String(300))
    phone: Mapped[str | None] = mapped_column(String(20))  # E.164
    email: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(100))
    region: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(100))
    roles: Mapped[list[str]] = mapped_column(JSON)  # valores de enums.Role
    type: Mapped[list[str]] = mapped_column(JSON)  # valores de enums.CompanyType
    customer_status: Mapped[e.CustomerStatus | None] = mapped_column(enum_column(e.CustomerStatus))
    supplier_status: Mapped[e.SupplierStatus | None] = mapped_column(enum_column(e.SupplierStatus))
    description: Mapped[str | None] = mapped_column(Text)
    # Days the company has to pay a document (empty: [invoicing.payments] default_terms_days)
    payment_terms_days: Mapped[int | None] = mapped_column(Integer)
    preferred_payment_method: Mapped[e.PaymentMethod | None] = mapped_column(enum_column(e.PaymentMethod))
    # Created by the notes agent and not yet confirmed by the user
    pending_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Short summary of how the customer is going, rewritten by the notes agent (description is the user's own)
    agent_summary: Mapped[str | None] = mapped_column(Text)
    agent_summary_at: Mapped[datetime | None] = mapped_column(DateTime)

    contacts: Mapped[list["Contact"]] = relationship(back_populates="company")
    status_changes: Mapped[list["StatusChange"]] = relationship(
        back_populates="company", order_by="StatusChange.changed_at.desc()", viewonly=True
    )

    @property
    def primary_contact(self) -> Optional["Contact"]:
        """The contact marked as primary, if any."""
        return next((c for c in self.contacts if c.is_primary), None)

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return self.name


class Contact(Base):
    """A person: someone working for a company or a private customer (no company)."""

    __tablename__ = "contact"
    # The commercial status belongs to the company: only a private customer (no company) has its own
    __table_args__ = (
        CheckConstraint(
            "company_id IS NULL OR (customer_status IS NULL AND supplier_status IS NULL)",
            name="ck_contact_status_only_private",
        ),
    )

    id: Mapped[uuid.UUID] = pk_column()
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"), index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    position: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(20), index=True)  # E.164; identifica en WhatsApp
    email: Mapped[str | None] = mapped_column(String(200))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only for private customers: a contact of a company shows the company's status (see `current_*`)
    customer_status: Mapped[e.CustomerStatus | None] = mapped_column(enum_column(e.CustomerStatus))
    supplier_status: Mapped[e.SupplierStatus | None] = mapped_column(enum_column(e.SupplierStatus))
    # Fiscal data of a private customer, needed only if they ask for a full invoice
    tax_id: Mapped[str | None] = mapped_column(String(30))
    billing_address: Mapped[str | None] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text)
    # Created by the notes agent and not yet confirmed by the user
    pending_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    company: Mapped[Optional["Company"]] = relationship(back_populates="contacts", lazy="joined")

    @property
    def current_customer_status(self) -> e.CustomerStatus | None:
        """The customer status that applies: the company's one, or the contact's own for a private customer."""
        return self.company.customer_status if self.company is not None else self.customer_status

    @property
    def current_supplier_status(self) -> e.SupplierStatus | None:
        """The supplier status that applies: the company's one, or the contact's own for a private customer."""
        return self.company.supplier_status if self.company is not None else self.supplier_status
    def __str__(self) -> str:
        """Readable name shown in the interface."""
        company = self.company.name if self.company else "Particular"
        return f"{self.first_name} {self.last_name or ''} ({company})".replace("  ", " ")


class CommunicationPreference(Base):
    """How, from when and about what a contact wants to receive the regular updates of what there is.

    One row per contact and channel. `interests` holds product families ([inventory] product_families);
    empty means every family. A contact that unsubscribes keeps the row with status 'baja'.
    """

    __tablename__ = "communication_preference"
    __table_args__ = (
        Index(
            "uq_communication_preference_contact_channel", "contact_id", "channel",
            unique=True, postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = pk_column()
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contact.id"), index=True)
    channel: Mapped[e.CommunicationChannel] = mapped_column(enum_column(e.CommunicationChannel))
    interests: Mapped[list[str]] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    starts_on: Mapped[date | None] = mapped_column(Date)  # empty: from now on
    frequency: Mapped[str] = mapped_column(String(30))  # a key of [communications.frequencies]
    status: Mapped[e.PreferenceStatus] = mapped_column(
        enum_column(e.PreferenceStatus), default=e.PreferenceStatus.ACTIVE
    )
    consent_at: Mapped[date | None] = mapped_column(Date)
    consent_source: Mapped[e.ConsentSource | None] = mapped_column(enum_column(e.ConsentSource))
    notes: Mapped[str | None] = mapped_column(Text)
    source_interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))
    created_by_agent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    contact: Mapped["Contact"] = relationship(foreign_keys=[contact_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.contact} · {self.channel} · {self.status}"


# Status columns whose changes are recorded in status_change
STATUS_FIELDS = ("customer_status", "supplier_status")


class StatusChange(Base):
    """One change of the commercial status of a company or of a private customer (for the funnel)."""

    __tablename__ = "status_change"

    id: Mapped[uuid.UUID] = pk_column()
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"), index=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contact.id"), index=True)
    field: Mapped[str] = mapped_column(String(40))  # one of STATUS_FIELDS
    old_value: Mapped[str | None] = mapped_column(String(40))
    new_value: Mapped[str | None] = mapped_column(String(40))
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    company: Mapped[Optional["Company"]] = relationship(back_populates="status_changes")
    contact: Mapped[Optional["Contact"]] = relationship()

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.field}: {self.old_value} → {self.new_value}"


def _status_value(value) -> str | None:
    """A status as stored (the enum value), or None."""
    return getattr(value, "value", value)


@event.listens_for(Session, "before_flush")
def _record_status_changes(session: Session, flush_context, instances) -> None:
    """Record every change of a commercial status, whatever code makes it (API, agents, scripts)."""
    for target in [*session.new, *session.dirty]:
        if not isinstance(target, (Company, Contact)):
            continue
        state = inspect(target)
        for field in STATUS_FIELDS:
            history = state.attrs[field].history
            if not history.has_changes():
                continue
            old = None if target in session.new or not history.deleted else _status_value(history.deleted[0])
            new = _status_value(history.added[0]) if history.added else None
            if old == new:
                continue
            owner = {"company": target} if isinstance(target, Company) else {"contact": target}
            session.add(StatusChange(field=field, old_value=old, new_value=new, **owner))


class Interaction(Base):
    """A call, email, meeting, WhatsApp exchange or other contact with a company."""

    __tablename__ = "interaction"
    # evita duplicados por canal (los borrados no cuentan)
    __table_args__ = (
        Index("uq_interaction_source_external_id", "source", "external_id", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = pk_column()
    # Nullable: a voice note can be saved before it is linked to a company (an agent links it later)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"), index=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contact.id"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    type: Mapped[e.InteractionType] = mapped_column(enum_column(e.InteractionType))
    direction: Mapped[e.Direction | None] = mapped_column(enum_column(e.Direction))
    summary: Mapped[str | None] = mapped_column(Text)  # empty for voice notes: only the transcript is kept
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[e.InteractionSource] = mapped_column(enum_column(e.InteractionSource))
    audio_url: Mapped[str | None] = mapped_column(String(500))
    transcript: Mapped[str | None] = mapped_column(Text)
    processing_status: Mapped[e.ProcessingStatus] = mapped_column(
        enum_column(e.ProcessingStatus), default=e.ProcessingStatus.PENDING, index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(200))
    # A complaint or problem (product in bad state, late delivery): shown on the company and read by the agent
    is_incident: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # What the notes agent asked the user ({"question": str, "options": [str]}) and the user's answer;
    # while unanswered the note stays 'requiere_respuesta'
    agent_question: Mapped[dict | None] = mapped_column(JSON)
    agent_answer: Mapped[str | None] = mapped_column(Text)
    company: Mapped[Optional["Company"]] = relationship(foreign_keys=[company_id], lazy="joined")
    contact: Mapped[Optional["Contact"]] = relationship(foreign_keys=[contact_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        company = self.company.name if self.company else "Sin asignar"
        return f"{self.occurred_at:%Y-%m-%d} · {company} · {self.type}"


# ------------------------------------------------------------------ Workspace (outside the CRM)


class VoiceMemo(Base):
    """A personal voice memo: only its transcript is kept. It lives outside the CRM schema.

    The daily local task pulls the pending memos, polishes them and publishes them in the
    dashboard's notes section; it then marks them as exported.
    """

    __tablename__ = "voice_memo"
    __table_args__ = {"schema": settings.workspace.schema}

    id: Mapped[uuid.UUID] = pk_column()
    recorded_at: Mapped[datetime] = mapped_column(DateTime)
    transcript: Mapped[str] = mapped_column(Text)
    export_status: Mapped[e.MemoExportStatus] = mapped_column(
        enum_column(e.MemoExportStatus), default=e.MemoExportStatus.PENDING, index=True
    )
    exported_at: Mapped[datetime | None] = mapped_column(DateTime)

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.recorded_at:%Y-%m-%d %H:%M} · {self.transcript[:40]}"


class Article(Base):
    """A blog article being recorded: one or more transcribed recordings and an optional photo.

    Once finished, the daily task pulls it, Claude writes the article and a script sends it to
    WordPress as a draft pending review; the article is then marked as published.
    """

    __tablename__ = "article"
    __table_args__ = {"schema": settings.workspace.schema}

    id: Mapped[uuid.UUID] = pk_column()
    status: Mapped[e.ArticleStatus] = mapped_column(
        enum_column(e.ArticleStatus), default=e.ArticleStatus.DRAFT, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    wp_post_id: Mapped[int | None] = mapped_column(Integer)
    wp_post_link: Mapped[str | None] = mapped_column(String(500))
    # True when the article was merged into a post that already existed instead of getting its own
    merged: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Featured photo: kept in the database only until the article reaches WordPress
    image_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    image_mime_type: Mapped[str | None] = mapped_column(String(100))
    image_filename: Mapped[str | None] = mapped_column(String(200))
    recordings: Mapped[list["ArticleRecording"]] = relationship(
        order_by="ArticleRecording.position", lazy="selectin", viewonly=True
    )

    @property
    def has_image(self) -> bool:
        """Whether a photo is attached (without loading its bytes)."""
        return self.image_mime_type is not None

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.status}"


class ArticleRecording(Base):
    """One transcribed recording of an article; the audio itself is never kept."""

    __tablename__ = "article_recording"
    __table_args__ = {"schema": settings.workspace.schema}

    id: Mapped[uuid.UUID] = pk_column()
    article_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{settings.workspace.schema}.article.id"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(DateTime)
    transcript: Mapped[str] = mapped_column(Text)

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.position}. {self.transcript[:40]}"


# ------------------------------------------------------------------ Productos y stock


class Product(Base):
    """A commercial product offered for sale."""

    __tablename__ = "product"

    id: Mapped[uuid.UUID] = pk_column()
    name: Mapped[str] = mapped_column(String(200))
    species: Mapped[str | None] = mapped_column(String(200))
    format: Mapped[e.ProductFormat] = mapped_column(enum_column(e.ProductFormat))
    # Group a customer can be interested in (setas, trufa...): one of [inventory] product_families
    family: Mapped[str | None] = mapped_column(String(50), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    base_unit: Mapped[str] = mapped_column(String(20), default=settings.inventory.default_unit)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    tax_rate: Mapped[Decimal] = mapped_column(PCT)
    target_net_margin: Mapped[Decimal] = mapped_column(PCT)
    # Other names customers use for it (e.g. "chantarelas" for "rebozuelos"); the order agent matches them
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list, server_default=text("'[]'"))

    __table_args__ = (
        # The same name can be repeated with another species or description (md5: descriptions have no limit)
        Index("uq_product_name_species_description", "name", text("coalesce(species, '')"),
              text("md5(coalesce(description, ''))"), unique=True, postgresql_where=text("deleted_at IS NULL")),
        CheckConstraint("target_net_margin >= 0 AND target_net_margin < 1", name="ck_margin_range"),
        CheckConstraint("tax_rate >= 0 AND tax_rate < 1", name="ck_tax_range"),
    )

    @property
    def label(self) -> str:
        """Name, species and description: what tells it apart from other products with the same name."""
        return " · ".join(part for part in (self.name, self.species, self.description) if part)

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return self.name


class Lot(Base):
    """A physical batch of a product, kept for stock control and traceability."""

    __tablename__ = "lot"

    id: Mapped[uuid.UUID] = pk_column()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("product.id"), index=True)
    supplier_company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"))
    lot_code: Mapped[str] = mapped_column(String(100))
    received_at: Mapped[datetime] = mapped_column(DateTime)
    quantity_received: Mapped[Decimal] = mapped_column(QTY)
    unit: Mapped[str] = mapped_column(String(20), default=settings.inventory.default_unit)
    purchase_cost_per_unit: Mapped[Decimal] = mapped_column(MONEY)
    additional_costs: Mapped[Decimal] = mapped_column(MONEY, default=0)  # total del lote
    expiry_date: Mapped[date | None] = mapped_column(Date)
    # Bloqueo manual (calidad, sanidad). Disponible/agotado/caducado se derivan en lot_stock.
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        Index("uq_lot_lot_code", "lot_code", unique=True, postgresql_where=text("deleted_at IS NULL")),
        CheckConstraint("quantity_received > 0", name="ck_lot_qty_positive"),
    )
    product: Mapped["Product"] = relationship(foreign_keys=[product_id], lazy="joined")
    supplier: Mapped[Optional["Company"]] = relationship(foreign_keys=[supplier_company_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.lot_code} ({self.product.name})"


class LotAdjustment(Base):
    """A write-off or correction (shrinkage, expiry, sample, gift) applied to a lot."""

    __tablename__ = "lot_adjustment"

    id: Mapped[uuid.UUID] = pk_column()
    lot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lot.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY)  # positivo = reducción
    reason: Mapped[e.AdjustmentReason] = mapped_column(enum_column(e.AdjustmentReason))
    adjusted_at: Mapped[datetime] = mapped_column(DateTime)
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (CheckConstraint("quantity > 0", name="ck_adj_qty_positive"),)
    lot: Mapped["Lot"] = relationship(foreign_keys=[lot_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.reason} {self.quantity} · {self.lot.lot_code}"


# ------------------------------------------------------------------------ Pedidos


class Order(Base):
    """An explicit customer request; it can exist before a price is agreed.

    The orders of receipts to individuals have no company (and maybe no contact).
    """

    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = pk_column()
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"), index=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contact.id"))
    requested_at: Mapped[datetime] = mapped_column(DateTime)
    requested_delivery_date: Mapped[date | None] = mapped_column(Date)  # NUEVO respecto al Excel
    status: Mapped[e.OrderStatus] = mapped_column(enum_column(e.OrderStatus), default=e.OrderStatus.NEW)
    notes: Mapped[str | None] = mapped_column(Text)
    source_interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))
    created_by_agent: Mapped[bool] = mapped_column(Boolean, default=False)

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order")
    company: Mapped[Optional["Company"]] = relationship(foreign_keys=[company_id], lazy="joined")
    contact: Mapped[Optional["Contact"]] = relationship(foreign_keys=[contact_id], lazy="joined")
    source_interaction: Mapped[Optional["Interaction"]] = relationship(foreign_keys=[source_interaction_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        customer = self.company.name if self.company else "Particular"
        return f"{customer} · {self.requested_at:%Y-%m-%d}"


class OrderDraft(Base):
    """An order found in a voice note with data missing or doubtful: the user completes it.

    Once the user marks it as complete the real order is created (`order_id`). `items` is a list of
    {"product_id": str | None, "product_name": str | None, "quantity": str | None, "unit": str | None}
    where `product_name` is what the customer said.
    """

    __tablename__ = "order_draft"

    id: Mapped[uuid.UUID] = pk_column()
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"), index=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"))
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contact.id"))
    requested_delivery_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    items: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str | None] = mapped_column(Text)  # what the agent could not resolve
    status: Mapped[e.OrderDraftStatus] = mapped_column(
        enum_column(e.OrderDraftStatus), default=e.OrderDraftStatus.PENDING, index=True
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"))

    company: Mapped[Optional["Company"]] = relationship(foreign_keys=[company_id], lazy="joined")
    contact: Mapped[Optional["Contact"]] = relationship(foreign_keys=[contact_id], lazy="joined")
    interaction: Mapped[Optional["Interaction"]] = relationship(foreign_keys=[interaction_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"Borrador de pedido · {self.company.name if self.company else '?'}"


class OrderItem(Base):
    """One requested product within an order."""

    __tablename__ = "order_item"

    id: Mapped[uuid.UUID] = pk_column()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("product.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    unit: Mapped[str] = mapped_column(String(20), default=settings.inventory.default_unit)
    notes: Mapped[str | None] = mapped_column(Text)
    # Único precio que se guarda: el acordado con el cliente (IVA incluido, salvo en trufa: sin IVA). Vacío hasta acordarlo.
    agreed_unit_price_after_tax: Mapped[Decimal | None] = mapped_column(MONEY)

    order: Mapped[Order] = relationship(back_populates="items", lazy="joined")

    __table_args__ = (CheckConstraint("quantity > 0", name="ck_item_qty_positive"),)
    product: Mapped["Product"] = relationship(foreign_keys=[product_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.quantity} {self.unit} {self.product.name} · {self.order}"


class LotAllocation(Base):
    """Stock of a lot reserved for, or consumed by, an order line."""

    __tablename__ = "lot_allocation"

    id: Mapped[uuid.UUID] = pk_column()
    lot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lot.id"), index=True)
    order_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("order_item.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY)
    status: Mapped[e.AllocationStatus] = mapped_column(
        enum_column(e.AllocationStatus), default=e.AllocationStatus.RESERVED
    )
    allocated_at: Mapped[datetime] = mapped_column(DateTime)

    __table_args__ = (CheckConstraint("quantity > 0", name="ck_alloc_qty_positive"),)
    lot: Mapped["Lot"] = relationship(foreign_keys=[lot_id], lazy="joined")
    order_item: Mapped["OrderItem"] = relationship(foreign_keys=[order_item_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.quantity} from {self.lot.lot_code}"


# ------------------------------------------------------------ Facturación y cobros


class Invoice(Base):
    """A billing document; it may come from an order or be issued by hand."""

    __tablename__ = "invoice"
    __table_args__ = (
        UniqueConstraint("invoice_type", "series_key", "fiscal_year", "sequence_number"),
        # Only one counting document holds a traceability number: a voided receipt frees it (its document can be
        # converted again) and a rectifying receipt may keep the one of the receipt it replaces
        Index(
            "uq_invoice_traceability_number", "traceability_number", unique=True,
            postgresql_where=text(
                "status NOT IN ('anulada', 'rectificada', 'convertido', 'sustituido') AND deleted_at IS NULL"
            ),
        ),
    )

    id: Mapped[uuid.UUID] = pk_column()
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"), index=True)
    # False when the invoice was issued for an order that already existed: deleting it keeps the order
    order_created: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"), index=True)
    invoice_type: Mapped[e.InvoiceType] = mapped_column(
        enum_column(e.InvoiceType), default=e.InvoiceType.VDA
    )
    invoice_number: Mapped[str | None] = mapped_column(String(50), unique=True)
    series_key: Mapped[str] = mapped_column(String(20), default="")  # company series; "" = the general one
    # Number of the traceability document of a REAGP receipt, taken from the general VDA series
    traceability_number: Mapped[str | None] = mapped_column(String(50))
    fiscal_year: Mapped[int | None] = mapped_column()
    sequence_number: Mapped[int | None] = mapped_column()
    issue_date: Mapped[date | None] = mapped_column(Date)  # fecha de expedición
    operation_date: Mapped[date | None] = mapped_column(Date)  # fecha de operación
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[e.InvoiceStatus] = mapped_column(
        enum_column(e.InvoiceStatus), default=e.InvoiceStatus.DRAFT
    )
    # Historical copy of the company billing data as issued: later edits to the company
    # never change an issued invoice.
    customer_name: Mapped[str | None] = mapped_column(String(200))
    customer_tax_id: Mapped[str | None] = mapped_column(String(30))
    customer_address: Mapped[str | None] = mapped_column(String(300))
    # VDA receipts to a company follow the REAGP: flat-rate compensation added and IRPF withheld.
    # The rates are copied when issuing, so a later change in settings never alters an issued receipt.
    buyer_type: Mapped[e.BuyerType] = mapped_column(
        enum_column(e.BuyerType), default=e.BuyerType.INDIVIDUAL
    )
    compensation_rate: Mapped[Decimal] = mapped_column(PCT, default=0)
    withholding_rate: Mapped[Decimal] = mapped_column(PCT, default=0)
    notes: Mapped[str | None] = mapped_column(Text)
    # Emailing of the PDF
    email_status: Mapped[e.EmailStatus] = mapped_column(
        enum_column(e.EmailStatus), default=e.EmailStatus.PENDING
    )
    email_recipient: Mapped[str | None] = mapped_column(String(200))
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    email_error: Mapped[str | None] = mapped_column(Text)
    # An issued document is never deleted: it is voided, with the reason and the moment
    void_reason: Mapped[str | None] = mapped_column(Text)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime)
    # A rectifying document points at the one it replaces (which becomes "rectificada")
    rectified_invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoice.id"), index=True)
    rectification_reason: Mapped[str | None] = mapped_column(Text)
    # By substitution (the original stops counting) or by differences (both count); only on rectifying ones
    rectification_type: Mapped[e.RectificationType | None] = mapped_column(enum_column(e.RectificationType))
    # "No rectificar": the company's fiscal data (fingerprint) for which its change alert was dismissed
    fiscal_alert_dismissed_key: Mapped[str | None] = mapped_column(String(64))
    # A VDA receipt with the buyer's data points at the ticket to an individual it replaces ("sustituido")
    replaces_invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoice.id"), index=True)
    # The total is NOT stored: it is calculated from the lines (view invoice_balance).

    items: Mapped[list["InvoiceItem"]] = relationship(back_populates="invoice", order_by="InvoiceItem.position")
    order: Mapped[Optional["Order"]] = relationship(foreign_keys=[order_id], lazy="joined")
    company: Mapped[Optional["Company"]] = relationship(foreign_keys=[company_id], lazy="joined")
    rectified_invoice: Mapped[Optional["Invoice"]] = relationship(
        foreign_keys=[rectified_invoice_id], remote_side=[id], back_populates="rectifications"
    )
    rectifications: Mapped[list["Invoice"]] = relationship(
        foreign_keys=[rectified_invoice_id], back_populates="rectified_invoice", viewonly=True
    )
    replaces: Mapped[Optional["Invoice"]] = relationship(
        foreign_keys=[replaces_invoice_id], remote_side=[id], back_populates="replacements"
    )
    replacements: Mapped[list["Invoice"]] = relationship(
        foreign_keys=[replaces_invoice_id], back_populates="replaces", viewonly=True
    )
    # Traceability documents covered by this REAGP receipt, and the receipts that cover this document
    sources: Mapped[list["Invoice"]] = relationship(
        secondary="invoice_source", primaryjoin="Invoice.id == InvoiceSource.receipt_id",
        secondaryjoin="Invoice.id == InvoiceSource.source_id", viewonly=True, order_by="Invoice.invoice_number",
    )
    receipts: Mapped[list["Invoice"]] = relationship(
        secondary="invoice_source", primaryjoin="Invoice.id == InvoiceSource.source_id",
        secondaryjoin="Invoice.id == InvoiceSource.receipt_id", viewonly=True,
    )
    # Delivery notes this invoice groups (see DeliveryNote)
    delivery_notes: Mapped[list["DeliveryNote"]] = relationship(
        back_populates="invoice", order_by="DeliveryNote.delivery_date"
    )

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.invoice_number or 'Draft'} · {self.customer_name or self.order}"


class InvoiceSource(Base):
    """Link between a REAGP receipt and a traceability document (VDA receipt) that it covers.

    One receipt can cover several documents of the same customer (e.g. a whole month).
    """

    __tablename__ = "invoice_source"
    __table_args__ = (UniqueConstraint("receipt_id", "source_id"),)

    id: Mapped[uuid.UUID] = pk_column()
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoice.id"), index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoice.id"), index=True)

    receipt: Mapped[Invoice] = relationship(foreign_keys=[receipt_id])
    source: Mapped[Invoice] = relationship(foreign_keys=[source_id])

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.source_id} → {self.receipt_id}"


class InvoiceCounter(Base):
    """Last number issued per series and year; bumped atomically so numbers have no gaps."""

    __tablename__ = "invoice_counter"

    invoice_type: Mapped[e.InvoiceType] = mapped_column(enum_column(e.InvoiceType), primary_key=True)
    series_key: Mapped[str] = mapped_column(String(20), primary_key=True, default="")
    fiscal_year: Mapped[int] = mapped_column(primary_key=True)
    last_number: Mapped[int] = mapped_column(default=0)


class InvoiceItem(Base):
    """One line of an invoice."""

    __tablename__ = "invoice_item"

    id: Mapped[uuid.UUID] = pk_column()
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoice.id"), index=True)
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("order_item.id"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product.id"))
    position: Mapped[int] = mapped_column(default=0)
    product_name: Mapped[str | None] = mapped_column(String(200))  # copy, as issued
    species: Mapped[str | None] = mapped_column(String(200))  # copy, as issued (traceability)
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(QTY)
    unit: Mapped[str] = mapped_column(String(20))
    unit_price: Mapped[Decimal] = mapped_column(MONEY)  # sin IVA; se copia del pedido al emitir
    tax_rate: Mapped[Decimal] = mapped_column(PCT)
    notes: Mapped[str | None] = mapped_column(Text)

    invoice: Mapped[Invoice] = relationship(back_populates="items")
    order_item: Mapped[Optional["OrderItem"]] = relationship(foreign_keys=[order_item_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.description} × {self.quantity}"


class DeliveryNote(Base):
    """Goods handed over to a company before invoicing them ("hoja de entrega").

    It has no number and no VAT and does not count as a sale. Several of the same company and series
    are invoiced together later: the invoice they get is `invoice_id` (none while pending). Voiding that
    invoice leaves them pending again.
    """

    __tablename__ = "delivery_note"

    id: Mapped[uuid.UUID] = pk_column()
    invoice_type: Mapped[e.InvoiceType] = mapped_column(enum_column(e.InvoiceType))  # series that invoices it
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("company.id"), index=True)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoice.id"), index=True)
    # The order it delivers, when it was made from one (none: a sale without order until it is invoiced)
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"), index=True)
    delivery_date: Mapped[date] = mapped_column(Date)
    # Copy of the company billing data as delivered
    customer_name: Mapped[str | None] = mapped_column(String(200))
    customer_tax_id: Mapped[str | None] = mapped_column(String(30))
    customer_address: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)

    items: Mapped[list["DeliveryNoteItem"]] = relationship(
        back_populates="delivery_note", order_by="DeliveryNoteItem.position"
    )
    company: Mapped["Company"] = relationship(foreign_keys=[company_id], lazy="joined")
    invoice: Mapped[Optional[Invoice]] = relationship(back_populates="delivery_notes")
    order: Mapped[Optional["Order"]] = relationship(foreign_keys=[order_id])

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"Hoja de entrega {self.delivery_date} · {self.customer_name}"


class DeliveryNoteItem(Base):
    """One line of a delivery note; its price is the one without VAT that the invoice will use."""

    __tablename__ = "delivery_note_item"

    id: Mapped[uuid.UUID] = pk_column()
    delivery_note_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_note.id"), index=True)
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("order_item.id"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product.id"))
    position: Mapped[int] = mapped_column(default=0)
    product_name: Mapped[str | None] = mapped_column(String(200))  # copy, as delivered
    species: Mapped[str | None] = mapped_column(String(200))  # copy, as delivered
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(QTY)
    unit: Mapped[str] = mapped_column(String(20))
    unit_price: Mapped[Decimal] = mapped_column(MONEY)  # sin IVA

    delivery_note: Mapped[DeliveryNote] = relationship(back_populates="items")
    order_item: Mapped[Optional["OrderItem"]] = relationship(foreign_keys=[order_item_id])

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.description} × {self.quantity}"


class Payment(Base):
    """A payment received against an invoice."""

    __tablename__ = "payment"

    id: Mapped[uuid.UUID] = pk_column()
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoice.id"), index=True)
    paid_at: Mapped[datetime] = mapped_column(DateTime)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[e.PaymentMethod | None] = mapped_column(enum_column(e.PaymentMethod))
    reference: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (CheckConstraint("amount > 0", name="ck_payment_positive"),)
    invoice: Mapped["Invoice"] = relationship(foreign_keys=[invoice_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.amount} · {self.paid_at:%Y-%m-%d}"


Invoice.payments = relationship(Payment, foreign_keys=[Payment.invoice_id], order_by=Payment.paid_at, viewonly=True)


# ----------------------------------------------------------------------- Agentes


class AgentExecution(Base):
    """Log of one run of an AI agent."""

    __tablename__ = "agent_execution"

    id: Mapped[uuid.UUID] = pk_column()
    agent_name: Mapped[str] = mapped_column(String(100))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))
    input: Mapped[dict | None] = mapped_column(JSON)
    tool_calls: Mapped[list | None] = mapped_column(JSON)
    output: Mapped[dict | str | None] = mapped_column(JSON)
    status: Mapped[e.AgentStatus] = mapped_column(enum_column(e.AgentStatus))
    model: Mapped[str | None] = mapped_column(String(100))
    cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    interaction: Mapped[Optional["Interaction"]] = relationship(foreign_keys=[interaction_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.agent_name} · {self.started_at:%Y-%m-%d %H:%M}"


class Alert(Base):
    """A notice for the user raised by an agent (stock problem, lot about to expire, note to review)."""

    __tablename__ = "alert"
    # One alert per type + entity + day: the dedupe key stops an agent from repeating itself
    __table_args__ = (
        Index("uq_alert_dedupe_key", "dedupe_key", unique=True, postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = pk_column()
    type: Mapped[e.AlertType] = mapped_column(enum_column(e.AlertType), index=True)
    severity: Mapped[e.AlertSeverity] = mapped_column(enum_column(e.AlertSeverity))
    message: Mapped[str] = mapped_column(Text)
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product.id"))
    lot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lot.id"))
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"))
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"))
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))
    # Extra structured data, e.g. the companies suggested for a lot about to expire
    data: Mapped[dict | None] = mapped_column(JSON)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(200))

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.type} · {self.message[:60]}"


class AgentAction(Base):
    """One tool call of the notes agent: what it did, why, and which row it created or changed (to undo it)."""

    __tablename__ = "agent_action"

    id: Mapped[uuid.UUID] = pk_column()
    execution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_execution.id"), index=True)
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"), index=True)
    tool: Mapped[str] = mapped_column(String(100))
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON)
    reasoning: Mapped[str | None] = mapped_column(Text)
    target_table: Mapped[str | None] = mapped_column(String(100))
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Validated and logged but not applied (agent trial runs)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.tool} · {self.created_at:%Y-%m-%d %H:%M}" if self.created_at else self.tool


class AgentProposal(Base):
    """An action the notes agent may not apply by itself: it waits until the user applies or discards it."""

    __tablename__ = "agent_proposal"

    id: Mapped[uuid.UUID] = pk_column()
    execution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_execution.id"))
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))
    tool: Mapped[str] = mapped_column(String(100))
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    reasoning: Mapped[str | None] = mapped_column(Text)
    status: Mapped[e.ProposalStatus] = mapped_column(
        enum_column(e.ProposalStatus), default=e.ProposalStatus.PENDING, index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_by: Mapped[str | None] = mapped_column(String(100))

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"Propuesta {self.tool} · {self.status}"


# ------------------------------------------------------------------------ Tareas


class Task(Base):
    """Something the user has to do about a customer, an order or an invoice (shown on the home panel).

    Some kinds close by themselves: a 'crear_factura' task when an invoice of its order is issued,
    a 'registrar_cobro' task when its invoice is paid. `dedupe_key` stops the same task being created twice.
    """

    __tablename__ = "task"
    __table_args__ = (
        Index("uq_task_dedupe_key", "dedupe_key", unique=True, postgresql_where=text("deleted_at IS NULL")),
        CheckConstraint(
            "company_id IS NOT NULL OR contact_id IS NOT NULL OR order_id IS NOT NULL OR invoice_id IS NOT NULL",
            name="ck_task_has_subject",
        ),
    )

    id: Mapped[uuid.UUID] = pk_column()
    kind: Mapped[e.TaskKind] = mapped_column(enum_column(e.TaskKind), default=e.TaskKind.FREE)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    status: Mapped[e.TaskStatus] = mapped_column(enum_column(e.TaskStatus), default=e.TaskStatus.PENDING, index=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company.id"), index=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contact.id"))
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"), index=True)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoice.id"), index=True)
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))  # the note it came from
    created_by_agent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_reason: Mapped[e.TaskCloseReason | None] = mapped_column(enum_column(e.TaskCloseReason))
    dedupe_key: Mapped[str | None] = mapped_column(String(200))

    company: Mapped[Optional["Company"]] = relationship(foreign_keys=[company_id], lazy="joined")
    contact: Mapped[Optional["Contact"]] = relationship(foreign_keys=[contact_id], lazy="joined")

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return self.title


class CompanyFact(Base):
    """One line of the "Lo que hay que saber" block of a company (preferences, delivery, payment...).

    `topic` is free text: a company only has the topics that came up when talking to it. When a fact
    changes, the old one is archived and points to the new one (`replaced_by_id`).
    """

    __tablename__ = "company_fact"
    __table_args__ = (
        Index("ix_company_fact_active", "company_id", postgresql_where=text("archived_at IS NULL AND deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = pk_column()
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("company.id"))
    topic: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    text: Mapped[str] = mapped_column(Text)
    source_interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interaction.id"))
    created_by_agent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    seen_at: Mapped[datetime | None] = mapped_column(DateTime)  # empty: shown as "nuevo"
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company_fact.id"))

    def __str__(self) -> str:
        """Readable name shown in the interface."""
        return f"{self.topic}: {self.text[:60]}"
