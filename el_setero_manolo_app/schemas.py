"""Pydantic schemas for the API input and output."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import enums as e
from .config import settings

T = TypeVar("T")


class ORMModel(BaseModel):
    """Base of the output schemas: they are built from SQLAlchemy objects."""

    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """One page of a listing."""

    items: list[T]
    total: int
    page: int
    page_size: int


# --------------------------------------------------------------------- Companies


class CompanyIn(BaseModel):
    """Data to create a company."""

    name: str = Field(min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=30)
    billing_name: str | None = Field(default=None, max_length=200)
    billing_address: str | None = Field(default=None, max_length=300)
    website: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=200)
    # Mandatory when creating: it must include the city, from which province and country are found
    address: str = Field(min_length=1, max_length=300)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    roles: list[e.Role] = Field(min_length=1)
    type: list[e.CompanyType] = Field(min_length=1)
    customer_status: e.CustomerStatus | None = None
    supplier_status: e.SupplierStatus | None = None
    description: str | None = None

    @model_validator(mode="after")
    def _default_billing_address(self):
        """Bill to the normal address unless a different billing address is given."""
        if not self.billing_address:
            self.billing_address = self.address
        return self


class CompanyUpdate(BaseModel):
    """Partial update of a company: only the fields sent are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=30)
    billing_name: str | None = Field(default=None, max_length=200)
    billing_address: str | None = Field(default=None, max_length=300)
    website: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    roles: list[e.Role] | None = Field(default=None, min_length=1)
    type: list[e.CompanyType] | None = Field(default=None, min_length=1)
    customer_status: e.CustomerStatus | None = None
    supplier_status: e.SupplierStatus | None = None
    description: str | None = None

    @field_validator("name", "roles", "type")
    @classmethod
    def _not_null(cls, value):
        """Required columns can be changed but not emptied."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value


class CustomerStatusUpdate(BaseModel):
    """Move a company to another step of the customer pipeline."""

    customer_status: e.CustomerStatus | None


class CompanyRef(ORMModel):
    """Minimal reference to a company, embedded in other records."""

    id: uuid.UUID
    name: str


class PrimaryContactOut(ORMModel):
    """Main contact of a company, as shown in the companies list."""

    id: uuid.UUID
    first_name: str
    last_name: str | None
    phone: str | None


class CompanyOut(ORMModel):
    """A company as returned by the API."""

    id: uuid.UUID
    name: str
    tax_id: str | None
    billing_name: str | None
    billing_address: str | None
    website: str | None
    phone: str | None
    email: str | None
    address: str | None
    city: str | None
    region: str | None
    country: str | None
    roles: list[str]
    type: list[str]
    customer_status: e.CustomerStatus | None
    supplier_status: e.SupplierStatus | None
    description: str | None
    primary_contact: PrimaryContactOut | None


class AddressParts(BaseModel):
    """City, province and country found in a free-text address (None when unknown)."""

    city: str | None = None
    region: str | None = None
    country: str | None = None


# ---------------------------------------------------------------------- Contacts


class ContactIn(BaseModel):
    """Data to create a contact; without `company_id` it is a private customer."""

    company_id: uuid.UUID | None = None
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    position: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=200)
    is_primary: bool = False
    customer_status: e.CustomerStatus | None = None
    supplier_status: e.SupplierStatus | None = None
    summary: str | None = None


class ContactUpdate(BaseModel):
    """Partial update of a contact."""

    company_id: uuid.UUID | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    position: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=200)
    is_primary: bool | None = None
    customer_status: e.CustomerStatus | None = None
    supplier_status: e.SupplierStatus | None = None
    summary: str | None = None

    @field_validator("first_name", "is_primary")
    @classmethod
    def _not_null(cls, value):
        """Required columns can be changed but not emptied."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value


class ContactRef(ORMModel):
    """Minimal reference to a contact, embedded in other records."""

    id: uuid.UUID
    first_name: str
    last_name: str | None


class ContactOut(ORMModel):
    """A contact as returned by the API."""

    id: uuid.UUID
    company_id: uuid.UUID | None
    first_name: str
    last_name: str | None
    position: str | None
    phone: str | None
    email: str | None
    is_primary: bool
    customer_status: e.CustomerStatus | None
    supplier_status: e.SupplierStatus | None
    summary: str | None
    company: CompanyRef | None


class CompanyDetail(CompanyOut):
    """A company with its contacts."""

    contacts: list[ContactOut]


# ------------------------------------------------------------------ Interactions


class InteractionIn(BaseModel):
    """Data to register an interaction by hand: with a company, a contact or both."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    occurred_at: datetime | None = None
    type: e.InteractionType
    direction: e.Direction | None = None
    summary: str = Field(min_length=1)
    notes: str | None = None

    @model_validator(mode="after")
    def _someone_is_linked(self):
        """An interaction typed by hand is always with somebody."""
        if self.company_id is None and self.contact_id is None:
            raise ValueError("Indica una empresa o un contacto")
        return self


class InteractionUpdate(BaseModel):
    """Partial update of an interaction (e.g. assign a company to an unassigned voice note)."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    occurred_at: datetime | None = None
    type: e.InteractionType | None = None
    direction: e.Direction | None = None
    summary: str | None = None
    notes: str | None = None

    @field_validator("occurred_at", "type")
    @classmethod
    def _not_null(cls, value):
        """Required columns can be changed but not emptied."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value


class InteractionOut(ORMModel):
    """An interaction as returned by the API."""

    id: uuid.UUID
    company_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    occurred_at: datetime
    type: e.InteractionType
    direction: e.Direction | None
    summary: str | None
    notes: str | None
    source: e.InteractionSource
    transcript: str | None
    processing_status: e.ProcessingStatus
    created_by: str | None
    company: CompanyRef | None
    contact: ContactRef | None


# --------------------------------------------------------------------- Voice memos


class VoiceMemoOut(ORMModel):
    """A voice memo (personal note outside the CRM) as returned by the API."""

    id: uuid.UUID
    recorded_at: datetime
    transcript: str
    export_status: e.MemoExportStatus
    exported_at: datetime | None
    created_by: str | None


class VoiceMemoMarkExported(BaseModel):
    """Ids of the memos the daily task has published."""

    ids: list[uuid.UUID] = Field(min_length=1)


# --------------------------------------------------------------------- Blog articles


class ArticleRecordingOut(ORMModel):
    """One transcribed recording of an article."""

    id: uuid.UUID
    position: int
    recorded_at: datetime
    transcript: str


class ArticleOut(ORMModel):
    """A blog article as returned by the API (the photo is fetched apart, never inlined)."""

    id: uuid.UUID
    status: e.ArticleStatus
    created_at: datetime
    finished_at: datetime | None
    published_at: datetime | None
    wp_post_id: int | None
    wp_post_link: str | None
    merged: bool
    has_image: bool
    image_filename: str | None
    recordings: list[ArticleRecordingOut]


class ArticleMarkPublished(BaseModel):
    """What WordPress answered once the article was sent as a draft."""

    wp_post_id: int
    wp_post_link: str = Field(min_length=1, max_length=500)
    merged: bool = False


# --------------------------------------------------------------------- Dashboard


class StatusCount(BaseModel):
    """Number of customers in one pipeline status."""

    customer_status: e.CustomerStatus
    count: int


class LotAlert(ORMModel):
    """A lot that needs attention (about to expire or running out)."""

    lot_id: uuid.UUID
    product_name: str
    lot_code: str
    expiry_date: date | None
    available_quantity: Decimal
    status: str


class SalesPeriod(BaseModel):
    """Delivered orders from `start` to today."""

    start: date
    total: Decimal
    orders: int
    orders_missing_price: int  # orders with some line without agreed price (it adds nothing)


class SalesSummaryOut(BaseModel):
    """Sales overview of the home screen."""

    week: SalesPeriod
    month: SalesPeriod
    outstanding_total: Decimal  # still to be collected from the issued invoices
    outstanding_invoices: int
    undelivered_total: Decimal
    undelivered_orders: int
    undelivered_missing_price: int


class DashboardOut(BaseModel):
    """Key figures shown on the home screen."""

    customers_by_status: list[StatusCount]
    interactions_short_window: int
    interactions_long_window: int
    short_window_days: int
    long_window_days: int
    pending_interactions: int
    unassigned_voice_notes: int
    expiring_lots: list[LotAlert]
    low_stock_lots: list[LotAlert]
    recent_interactions: list[InteractionOut]


# ---------------------------------------------------------------------- Products


class ProductIn(BaseModel):
    """Data to create a product; VAT and margin are fractions (0.10 = 10 %)."""

    name: str = Field(min_length=1, max_length=200)
    species: str | None = Field(default=None, max_length=200)
    format: e.ProductFormat
    description: str | None = None
    base_unit: str = Field(default_factory=lambda: settings.inventory.default_unit, min_length=1, max_length=20)
    is_active: bool = True
    tax_rate: Decimal = Field(default_factory=lambda: Decimal(str(settings.invoicing.vat_rate)), ge=0, lt=1, decimal_places=4)
    target_net_margin: Decimal = Field(ge=0, lt=1, decimal_places=4)
    aliases: list[str] = Field(default_factory=list)


class ProductUpdate(BaseModel):
    """Partial update of a product: only the fields sent are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    species: str | None = Field(default=None, max_length=200)
    format: e.ProductFormat | None = None
    description: str | None = None
    base_unit: str | None = Field(default=None, min_length=1, max_length=20)
    is_active: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, lt=1, decimal_places=4)
    target_net_margin: Decimal | None = Field(default=None, ge=0, lt=1, decimal_places=4)
    aliases: list[str] | None = None

    @field_validator("name", "format", "base_unit", "is_active", "tax_rate", "target_net_margin", "aliases")
    @classmethod
    def _not_null(cls, value):
        """Required columns can be changed but not emptied."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value


class ProductOut(ORMModel):
    """A product as returned by the API."""

    id: uuid.UUID
    name: str
    species: str | None
    format: e.ProductFormat
    description: str | None
    base_unit: str
    is_active: bool
    tax_rate: Decimal
    target_net_margin: Decimal
    aliases: list[str]


# ---------------------------------------------------------------------- Invoices


class InvoiceLineIn(BaseModel):
    """One line of an invoice (the unit price is before VAT); the product is mandatory."""

    product_id: uuid.UUID
    description: str = Field(min_length=1)
    unit: str = Field(min_length=1, max_length=20)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=4)
    order_item_id: uuid.UUID | None = None  # line of the order being invoiced (`order_id`)


class PreviewLineIn(BaseModel):
    """What is needed to total a line before the product is even chosen."""

    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=4)


class InvoicePreviewIn(BaseModel):
    """Lines to total before confirming; the series decides the VAT rate (default one when omitted).

    A REAGP receipt (`reagp`) also gets the compensation and the withholding.
    """

    invoice_type: e.InvoiceType | None = None
    reagp: bool = False
    lines: list[PreviewLineIn] = Field(min_length=1)


class NewInvoiceCompany(CompanyIn):
    """A company created while issuing an invoice.

    It is a customer by default (role and status "Cliente") and the fiscal data is mandatory:
    name, NIF/CIF and address (the billing address falls back to the normal one).
    """

    roles: list[e.Role] = Field(default_factory=lambda: [e.Role.CUSTOMER], min_length=1)
    customer_status: e.CustomerStatus | None = e.CustomerStatus.CUSTOMER
    tax_id: str = Field(min_length=1, max_length=30)
    billing_name: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _billing_address_required(self):
        """An invoice needs an address: either the billing one or the normal one."""
        if not self.billing_address:
            raise ValueError("Falta la dirección fiscal")
        return self


class InvoiceCreate(BaseModel):
    """Everything needed to issue an invoice.

    A receipt to a company belongs to a single one: either existing (`company_id`, whose billing
    data is copied into the invoice) or new (`new_company`). A VDA receipt to an individual
    (`buyer_type` "particular") is a plain ticket: no company and no customer data.
    A REAGP receipt (`reagp`) is always to a company. Dates default to today.
    """

    invoice_type: e.InvoiceType = e.InvoiceType.VDA
    buyer_type: e.BuyerType = e.BuyerType.COMPANY  # "particular": VDA ticket without customer
    reagp: bool = False  # VDA series only: REAGP receipt (compensation and withholding)
    traceability: bool = True  # only REAGP receipts: also issue their traceability document
    issue_date: date | None = None  # fecha de expedición
    operation_date: date | None = None  # fecha de operación
    company_id: uuid.UUID | None = None
    new_company: NewInvoiceCompany | None = None
    contact_id: uuid.UUID | None = None  # only receipts to an individual
    order_id: uuid.UUID | None = None  # invoice an existing order instead of creating one
    notes: str | None = None
    lines: list[InvoiceLineIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _company_matches_the_buyer(self):
        """A company buyer needs exactly one company (existing or new); an individual none."""
        if self.buyer_type == e.BuyerType.INDIVIDUAL:
            if self.company_id or self.new_company:
                raise ValueError("Un recibo a particular no lleva empresa")
        elif self.contact_id:
            raise ValueError("Solo los recibos a particulares se asocian a un contacto")
        elif (self.company_id is None) == (self.new_company is None):
            raise ValueError("Indica una empresa existente o los datos de una empresa nueva")
        return self

    @model_validator(mode="after")
    def _only_vda_has_tickets_and_reagp(self):
        """Tickets to individuals and REAGP receipts exist only in the VDA series."""
        individual = self.buyer_type == e.BuyerType.INDIVIDUAL
        if self.invoice_type != e.InvoiceType.VDA and (self.reagp or individual):
            raise ValueError("El recibo a particular y el REAGP solo existen en la serie VDA")
        if self.reagp and individual:
            raise ValueError("El recibo REAGP es siempre a una empresa")
        return self

    @model_validator(mode="after")
    def _reagp_lines_in_weight_unit(self):
        """A REAGP receipt with traceability needs exact weights for that document."""
        if not (self.reagp and self.traceability):
            return self
        unit = settings.invoicing.reagp.weight_unit
        if any(line.unit.strip().lower() != unit for line in self.lines):
            raise ValueError(f"En un recibo REAGP con trazabilidad todas las líneas deben ir en {unit}")
        return self


class InvoiceTotals(BaseModel):
    """Amounts of an invoice."""

    line_amounts: list[Decimal]
    taxable_base: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    compensation_rate: Decimal = Decimal("0")  # REAGP flat-rate compensation (added)
    compensation_amount: Decimal = Decimal("0")
    withholding_rate: Decimal = Decimal("0")  # IRPF withholding (subtracted)
    withholding_amount: Decimal = Decimal("0")
    total: Decimal


class InvoiceConfig(BaseModel):
    """Settings the invoice form needs."""

    enabled_types: list[e.InvoiceType]
    vat_rate: Decimal  # default rate
    vat_rates: dict[e.InvoiceType, Decimal]  # rate of each series (0 = no VAT)
    compensation_rate: Decimal  # REAGP receipts (VDA to a company)
    withholding_rate: Decimal
    weight_unit: str  # unit every line of a REAGP receipt must use
    email_enabled: bool  # when false the send buttons are disabled


class InvoiceLineOut(ORMModel):
    """A line as stored."""

    id: uuid.UUID
    product_id: uuid.UUID | None
    product_name: str | None
    species: str | None
    description: str
    unit: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal


class InvoiceOut(ORMModel):
    """An invoice with its lines and totals."""

    id: uuid.UUID
    invoice_number: str | None
    traceability_number: str | None
    invoice_type: e.InvoiceType
    issue_date: date | None
    operation_date: date | None
    status: e.InvoiceStatus
    company_id: uuid.UUID | None
    customer_name: str | None
    customer_tax_id: str | None
    customer_address: str | None
    buyer_type: e.BuyerType | None
    compensation_rate: Decimal | None
    withholding_rate: Decimal | None
    notes: str | None
    email_status: e.EmailStatus
    email_recipient: str | None
    email_sent_at: datetime | None
    email_error: str | None
    created_by: str | None
    items: list[InvoiceLineOut]
    totals: InvoiceTotals | None = None
    order_id: uuid.UUID | None = None
    contact: ContactRef | None = None  # contact of the order of the invoice
    paid: bool = False  # derived from the payments (view invoice_balance)


# ------------------------------------------------------------------------ Alerts


class AlertOut(ORMModel):
    """An alert raised by an agent."""

    id: uuid.UUID
    type: e.AlertType
    severity: e.AlertSeverity
    message: str
    product_id: uuid.UUID | None
    lot_id: uuid.UUID | None
    company_id: uuid.UUID | None
    order_id: uuid.UUID | None
    interaction_id: uuid.UUID | None
    data: dict | None
    read_at: datetime | None
    created_at: datetime


class UnreadCount(BaseModel):
    """Number of alerts the user has not read yet."""

    unread: int


# ------------------------------------------------------------------------ Orders


class OrderItemOut(ORMModel):
    """One line of an order."""

    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    quantity: Decimal
    unit: str
    notes: str | None
    agreed_unit_price_after_tax: Decimal | None

    @model_validator(mode="before")
    @classmethod
    def _product_name(cls, value):
        """Fill the product name from the related product when built from an ORM object."""
        if hasattr(value, "product"):
            return {
                "id": value.id, "product_id": value.product_id, "product_name": value.product.name,
                "quantity": value.quantity, "unit": value.unit, "notes": value.notes,
                "agreed_unit_price_after_tax": value.agreed_unit_price_after_tax,
            }
        return value


class InvoiceContactIn(BaseModel):
    """Contact of a receipt to an individual; null removes it."""

    contact_id: uuid.UUID | None


class InvoicePaymentIn(BaseModel):
    """Whether an invoice has been paid."""

    paid: bool


class InvoiceEmailStatusIn(BaseModel):
    """Whether an invoice counts as sent, set by hand (nothing is emailed)."""

    sent: bool


class OrderInvoiceRef(BaseModel):
    """An invoice of an order, with its payment state."""

    id: uuid.UUID
    invoice_number: str | None
    paid: bool


class OrderOut(ORMModel):
    """An order with its lines."""

    id: uuid.UUID
    company_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    requested_at: datetime
    requested_delivery_date: date | None
    status: e.OrderStatus
    notes: str | None
    source_interaction_id: uuid.UUID | None
    created_by_agent: bool
    created_by: str | None
    company: CompanyRef | None
    contact: ContactRef | None
    items: list[OrderItemOut]
    invoices: list[OrderInvoiceRef] = []


class OrderItemIn(BaseModel):
    """A line of an order being edited: with `id` it changes that line, without it a line is added."""

    id: uuid.UUID | None = None
    product_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    unit: str | None = None
    # Price agreed with the customer, VAT included; left untouched when not sent
    agreed_unit_price_after_tax: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)


class OrderCreate(BaseModel):
    """An order taken by hand; without `company_id` it is from a private customer."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    requested_delivery_date: date | None = None
    notes: str | None = None
    items: list[OrderItemIn] = Field(min_length=1)


class OrderUpdate(BaseModel):
    """Partial update of an order (customer, delivery date, status, notes, lines).

    When `items` is sent it is the full list of lines: the ones left out are removed.
    """

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    requested_delivery_date: date | None = None
    status: e.OrderStatus | None = None
    notes: str | None = None
    items: list[OrderItemIn] | None = None

    @field_validator("company_id", "status", "items")
    @classmethod
    def _not_null(cls, value):
        """Required columns can be changed but not emptied."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value


# ------------------------------------------------------------------- Order drafts


class DraftItem(BaseModel):
    """A line of a draft; every field may still be unknown."""

    product_id: uuid.UUID | None = None
    product_name: str | None = None  # what the customer said
    quantity: Decimal | None = None
    unit: str | None = None


class OrderDraftUpdate(BaseModel):
    """Partial update of a draft; `items`, when sent, replaces all the lines."""

    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    requested_delivery_date: date | None = None
    notes: str | None = None
    items: list[DraftItem] | None = None

    @field_validator("items")
    @classmethod
    def _not_null(cls, value):
        """The list of lines can be emptied but not nulled."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value


class OrderDraftOut(BaseModel):
    """A draft with what is still missing and the note it comes from."""

    id: uuid.UUID
    interaction_id: uuid.UUID | None
    company_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    requested_delivery_date: date | None
    notes: str | None
    reason: str | None
    status: e.OrderDraftStatus
    order_id: uuid.UUID | None
    items: list[DraftItem]
    missing: list[str]
    transcript: str | None
    company: CompanyRef | None
    contact: ContactRef | None


class OrderAgentRunOut(BaseModel):
    """Result of processing the pending voice notes."""

    processed: int
    orders_created: int
    needs_review: int
    errors: int


class ExtractedItem(BaseModel):
    """One product line the model found in a voice note."""

    model_config = ConfigDict(extra="forbid")

    product_name: str = Field(description="The product exactly as the speaker called it")
    quantity: float | None = Field(description="Amount in kilograms (convert grams); null if not said or vague")
    unit: str | None = Field(description="Unit if one was said, else null")


class NoteExtraction(BaseModel):
    """What the model understood from a voice note. Every field is required; unknown ones are null."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["order", "not_order", "unclear"] = Field(
        description="order: the customer asks for products; not_order: follow-up, comment or reminder; "
                    "unclear: you cannot tell what the note is about")
    contact_name: str | None = Field(description="Name of the person as said in the note, or null")
    company_name: str | None = Field(description="Name of the business as said in the note, or null")
    items: list[ExtractedItem] = Field(description="Requested products; empty when it is not an order")
    delivery_date: str | None = Field(description="YYYY-MM-DD, only if the note gives or implies a date, else null")
    summary: str = Field(description="One short sentence in Spanish")


class StockAgentRunOut(BaseModel):
    """Result of a run of the stock agent."""

    alerts_created: int
