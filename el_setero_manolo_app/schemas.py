"""Pydantic schemas for the API input and output."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import enums as e
from .config import settings
from .utils import check_allowed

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
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    preferred_payment_method: e.PaymentMethod | None = None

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
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    preferred_payment_method: e.PaymentMethod | None = None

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
    payment_terms_days: int | None = None
    preferred_payment_method: e.PaymentMethod | None = None
    pending_review: bool = False
    agent_summary: str | None = None
    agent_summary_at: datetime | None = None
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
    # Only private customers (no company) keep their own status; a company's contact uses the company's
    customer_status: e.CustomerStatus | None = None
    supplier_status: e.SupplierStatus | None = None
    tax_id: str | None = Field(default=None, max_length=30)
    billing_address: str | None = Field(default=None, max_length=300)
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
    tax_id: str | None = Field(default=None, max_length=30)
    billing_address: str | None = Field(default=None, max_length=300)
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
    # The status that applies: the company's one, or the contact's own for a private customer
    customer_status: e.CustomerStatus | None = Field(validation_alias="current_customer_status")
    supplier_status: e.SupplierStatus | None = Field(validation_alias="current_supplier_status")
    tax_id: str | None
    billing_address: str | None
    summary: str | None
    pending_review: bool = False
    company: CompanyRef | None


# ------------------------------------------------------- Communication preferences


def _interests(values: list[str]) -> list[str]:
    """Return the families as configured, without repeating any; raise when one is unknown."""
    families: list[str] = []
    for value in values:
        family = check_allowed(value, settings.inventory.product_families, "Familia")
        if family not in families:
            families.append(family)
    return families


def _frequency(value: str) -> str:
    """Return the frequency as configured, or raise when it is not in [communications.frequencies]."""
    return check_allowed(value, settings.communications.frequencies.as_dict(), "Frecuencia")


class CommunicationPreferenceIn(BaseModel):
    """How a contact wants to receive the regular updates through one channel."""

    channel: e.CommunicationChannel
    interests: list[str] = Field(default_factory=list)  # empty: every family
    starts_on: date | None = None
    frequency: str = Field(default_factory=lambda: settings.communications.default_frequency)
    status: e.PreferenceStatus = e.PreferenceStatus.ACTIVE
    consent_at: date | None = None
    consent_source: e.ConsentSource | None = None
    notes: str | None = None

    @field_validator("interests")
    @classmethod
    def _known_interests(cls, value: list[str]) -> list[str]:
        """Every interest must be one of [inventory] product_families."""
        return _interests(value)

    @field_validator("frequency")
    @classmethod
    def _known_frequency(cls, value: str) -> str:
        """The frequency must be one of [communications.frequencies]."""
        return _frequency(value)


class CommunicationPreferenceUpdate(BaseModel):
    """Partial change of a preference: only the fields sent are changed (the channel cannot change)."""

    interests: list[str] | None = None
    starts_on: date | None = None
    frequency: str | None = None
    status: e.PreferenceStatus | None = None
    consent_at: date | None = None
    consent_source: e.ConsentSource | None = None
    notes: str | None = None

    @field_validator("interests", "frequency", "status")
    @classmethod
    def _not_null(cls, value):
        """Required columns can be changed but not emptied."""
        if value is None:
            raise ValueError("No puede ser nulo")
        return value

    @field_validator("interests")
    @classmethod
    def _known_interests(cls, value: list[str]) -> list[str]:
        """Every interest must be one of [inventory] product_families."""
        return _interests(value)

    @field_validator("frequency")
    @classmethod
    def _known_frequency(cls, value: str) -> str:
        """The frequency must be one of [communications.frequencies]."""
        return _frequency(value)


class CommunicationPreferenceOut(ORMModel):
    """A communication preference as returned by the API."""

    id: uuid.UUID
    contact_id: uuid.UUID
    channel: e.CommunicationChannel
    interests: list[str]
    starts_on: date | None
    frequency: str
    status: e.PreferenceStatus
    consent_at: date | None
    consent_source: e.ConsentSource | None
    notes: str | None
    created_by_agent: bool
    created_at: datetime
    contact: ContactRef


class CommunicationOptionsOut(BaseModel):
    """The configurable values a preference can take, to offer them in the forms."""

    families: list[str]
    frequencies: list[str]
    default_frequency: str
    require_consent: bool


class StatusChangeOut(ORMModel):
    """One change of a commercial status."""

    field: str
    old_value: str | None
    new_value: str | None
    changed_at: datetime
    created_by: str | None


class CompanyDetail(CompanyOut):
    """A company with its contacts and the history of its statuses (newest first)."""

    contacts: list[ContactOut]
    status_changes: list[StatusChangeOut] = []


class ContactStatusUpdate(BaseModel):
    """Move a private customer to another step of the customer pipeline."""

    customer_status: e.CustomerStatus | None


class PipelineCard(BaseModel):
    """A company or a private customer in the pipeline."""

    kind: Literal["empresa", "particular"]
    id: uuid.UUID
    name: str
    city: str | None = None
    phone: str | None = None
    customer_status: e.CustomerStatus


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
    transcript: str | None = None  # to correct what the transcription of a voice note got wrong
    is_incident: bool | None = None

    @field_validator("occurred_at", "type", "is_incident")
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
    is_incident: bool = False
    # Question of the notes agent ({"question", "options"}) and the user's answer
    agent_question: dict | None = None
    agent_answer: str | None = None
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
    """Sales from `start` to today: the documents that count, by date of operation."""

    start: date
    total: Decimal  # revenue: base + REAGP compensation of the documents
    documents: int
    undocumented_orders: int  # delivered orders of the period that have no document yet


class SalesSummaryOut(BaseModel):
    """Sales overview of the home screen."""

    week: SalesPeriod
    month: SalesPeriod
    outstanding_total: Decimal  # still to be collected from the issued invoices
    outstanding_invoices: int
    undelivered_total: Decimal
    undelivered_orders: int
    undelivered_missing_price: int


class KilosRow(BaseModel):
    """Kilos of a product, of a customer or of a product bought by a customer."""

    product: str | None = None
    customer: str | None = None
    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None  # individuals only
    sold: Decimal  # invoiced or handed over
    ordered: Decimal  # orders still to be delivered


class KilosOut(BaseModel):
    """Kilos sold and on order in the period, with the biggest rows first."""

    sold: Decimal
    ordered: Decimal
    by_product: list[KilosRow]
    by_customer: list[KilosRow]
    by_product_customer: list[KilosRow]  # the rows of a product together, products as in `by_product`


class AnalyticsOut(BaseModel):
    """Figures to decide: sales, kilos by product and customer, conversion and collection."""

    start: date
    end: date
    revenue: Decimal
    documents: int
    kilos: KilosOut
    conversion_rate: Decimal | None  # reached "Cliente" / had any status, among those that moved in the period
    avg_days_to_customer: Decimal | None
    avg_days_to_pay: Decimal | None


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
    family: str | None = Field(default=None, max_length=50)
    description: str | None = None
    base_unit: str = Field(default_factory=lambda: settings.inventory.default_unit, min_length=1, max_length=20)
    is_active: bool = True
    tax_rate: Decimal = Field(default_factory=lambda: Decimal(str(settings.invoicing.vat_rate)), ge=0, lt=1, decimal_places=4)
    target_net_margin: Decimal = Field(ge=0, lt=1, decimal_places=4)
    aliases: list[str] = Field(default_factory=list)

    @field_validator("family")
    @classmethod
    def _known_family(cls, value: str | None) -> str | None:
        """The family must be one of [inventory] product_families."""
        return _product_family(value)


def _product_family(value: str | None) -> str | None:
    """Return the family as configured, None for an empty one, or raise when it is unknown."""
    if value is None or not value.strip():
        return None
    return check_allowed(value, settings.inventory.product_families, "Familia")


class ProductUpdate(BaseModel):
    """Partial update of a product: only the fields sent are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    species: str | None = Field(default=None, max_length=200)
    format: e.ProductFormat | None = None
    family: str | None = Field(default=None, max_length=50)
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

    @field_validator("family")
    @classmethod
    def _known_family(cls, value: str | None) -> str | None:
        """The family must be one of [inventory] product_families (null removes it)."""
        return _product_family(value)


class ProductOut(ORMModel):
    """A product as returned by the API."""

    id: uuid.UUID
    name: str
    species: str | None
    format: e.ProductFormat
    family: str | None = None
    description: str | None
    base_unit: str
    is_active: bool
    tax_rate: Decimal
    target_net_margin: Decimal
    aliases: list[str]


# ---------------------------------------------------------------------- Invoices


class PreviewLineIn(BaseModel):
    """What is needed to total a line before the product is even chosen.

    The price is either the base one (`unit_price`, before VAT and REAGP amounts) or the final one
    (`final_unit_price`, what the customer pays per unit); with the final one the base is worked out
    so the document totals exactly quantity x final price.
    """

    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    final_unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)

    @model_validator(mode="after")
    def _has_a_price(self):
        """One of the two prices is needed."""
        if self.unit_price is None and self.final_unit_price is None:
            raise ValueError("Falta el precio de la línea")
        return self


class InvoiceLineIn(PreviewLineIn):
    """One line of an invoice; the product is mandatory."""

    product_id: uuid.UUID
    description: str = Field(min_length=1)
    unit: str = Field(min_length=1, max_length=20)
    order_item_id: uuid.UUID | None = None  # line of the order being invoiced (`order_id`)


class InvoicePreviewIn(BaseModel):
    """Lines to total before confirming; the series decides the VAT rate (default one when omitted).

    A REAGP receipt (`reagp`) also gets the compensation and the withholding.
    """

    invoice_type: e.InvoiceType | None = None
    reagp: bool = False
    vat_rate: Decimal | None = Field(default=None, ge=0, lt=1)  # instead of the one of the series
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
    data is copied into the invoice) or new (`new_company`). A plain VDA receipt is always a ticket
    to an individual (`buyer_type` "particular"): no company and no customer data; it gets the
    buyer's data only when it becomes a REAGP receipt. A REAGP receipt (`reagp`) is always to a
    company. Dates default to today.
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
        if self.invoice_type == e.InvoiceType.VDA and not self.reagp and not individual:
            raise ValueError("El recibo VDA se emite siempre como particular: los datos fiscales se ponen al pasarlo a REAGP")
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


class InvoiceConvertIn(BaseModel):
    """A traceability document (VDA receipt) to cover with a REAGP receipt.

    When it was issued to an individual, the company that receives the REAGP receipt is chosen
    (`company_id`) or created (`new_company`). Dates default to today (issue) and to the date of the
    document (operation).
    """

    source_id: uuid.UUID
    company_id: uuid.UUID | None = None
    new_company: NewInvoiceCompany | None = None
    issue_date: date | None = None
    operation_date: date | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _at_most_one_company(self):
        """An existing company or a new one, never both."""
        if self.company_id and self.new_company:
            raise ValueError("Indica una empresa existente o una nueva, no las dos")
        return self


class InvoiceVoidIn(BaseModel):
    """Why an issued document is voided (it is kept, but no longer counts)."""

    reason: str = Field(min_length=1, max_length=1000)


class InvoiceRectifyIn(BaseModel):
    """A rectifying document, given with the right lines and fiscal data of the original.

    When the VAT rate or the customer's fiscal data change (only documents to a company; they default to
    the ones of the original) it is a rectification by substitution: the original becomes "rectificada". Otherwise it
    is by differences: only the adjustment is issued and the original keeps counting. `update_client`
    also saves the new data in the company record.
    """

    reason: str = Field(min_length=1, max_length=1000)
    lines: list[InvoiceLineIn] = Field(min_length=1)
    issue_date: date | None = None
    operation_date: date | None = None  # defaults to the one of the original
    notes: str | None = None
    vat_rate: Decimal | None = None  # one of [invoicing.vat_correction] rates
    customer_name: str | None = Field(default=None, min_length=1, max_length=200)
    customer_tax_id: str | None = Field(default=None, min_length=1, max_length=30)
    customer_address: str | None = Field(default=None, min_length=1, max_length=300)
    update_client: bool = False

    @model_validator(mode="after")
    def _update_needs_data(self):
        """Updating the company record needs the fiscal data to save."""
        if self.update_client and not (self.customer_name or self.customer_tax_id or self.customer_address):
            raise ValueError("Indica los datos fiscales que se guardan en la ficha del cliente")
        return self


class FiscalData(BaseModel):
    """Fiscal data of a customer: on a document (as issued) or in the company record (today)."""

    name: str | None
    tax_id: str | None
    address: str | None


class HistoryLink(BaseModel):
    """How a document relates to an earlier one: it replaces it, rectifies it or has it as traceability.

    A traceability number of a receipt's own is no document of its own (`id` is None); its entry is
    "emitido_con" the receipt it came with.
    """

    relation: Literal["sustituye", "rectifica", "trazabilidad", "emitido_con"]
    id: uuid.UUID | None
    invoice_number: str | None


class InvoiceHistoryEntry(BaseModel):
    """One document of the story of a sale (tickets, VDA receipts, REAGP receipts and rectifications)."""

    id: uuid.UUID | None  # None: a traceability number issued with a receipt, not a document of its own
    invoice_number: str | None
    traceability_number: str | None
    status: e.InvoiceStatus
    issue_date: date | None
    # recibo_vda, recibo_vda_empresa, recibo_reagp, rectificativo, trazabilidad_rectificativa,
    # trazabilidad_propia (a receipt's own traceability number) or otro
    kind: str
    rectification_type: e.RectificationType | None
    current: bool  # the document being read
    links: list[HistoryLink]  # relations to earlier documents of the story


class FiscalChangeAlert(BaseModel):
    """An issued document whose company changed its fiscal data since: to rectify or to dismiss."""

    invoice: "InvoiceRef"
    issue_date: date | None
    company_id: uuid.UUID
    company_name: str
    printed: FiscalData  # the data on the document
    current: FiscalData  # the data of the company today


class InvoiceRef(ORMModel):
    """Number and id of a related document."""

    id: uuid.UUID
    invoice_number: str | None
    status: e.InvoiceStatus
    traceability_number: str | None = None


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
    base_price_types: list[e.InvoiceType]  # series whose orders are agreed without VAT
    vat_options: list[Decimal]  # rates an issued invoice can be corrected to
    compensation_rate: Decimal  # REAGP receipts (VDA to a company)
    withholding_rate: Decimal
    weight_unit: str  # unit every line of a REAGP receipt must use
    email_enabled: bool  # when false the send buttons are disabled
    delivery_note_types: list[e.InvoiceType] = []  # series whose sales can go first on a delivery note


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


class CurrentLineOut(ORMModel):
    """A line of a document as it stands with its rectifications by differences (not stored as such)."""

    product_id: uuid.UUID | None
    product_name: str | None
    species: str | None
    description: str
    unit: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal


class DeliveryNoteRef(ORMModel):
    """Id and date of a delivery note (they have no number)."""

    id: uuid.UUID
    delivery_date: date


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
    paid_amount: Decimal = Decimal("0")
    outstanding_amount: Decimal = Decimal("0")
    balance_status: str | None = None  # status of the view: also "pagada" and "vencida"
    payments: list[PaymentOut] = []
    due_date: date | None = None
    void_reason: str | None = None
    voided_at: datetime | None = None
    rectification_reason: str | None = None
    rectification_type: e.RectificationType | None = None  # only on rectifying documents
    rectified_invoice: InvoiceRef | None = None  # the document this one rectifies
    rectified_by: InvoiceRef | None = None  # the document that replaces this one (by substitution)
    differences: list[InvoiceRef] = []  # issued rectifications by differences of this document
    replaced_documents: list[InvoiceRef] = []  # a rectification by substitution: its original and its differences
    current_items: list[CurrentLineOut] | None = None  # its lines with those differences applied, if any
    due_amount: Decimal = Decimal("0")  # collected on it: its total plus its rectifications by differences
    collected_on: InvoiceRef | None = None  # a rectification by differences: the original it is collected on
    current_total: Decimal | None = None  # what the sale amounts to with every rectification by differences
    chain_end: InvoiceRef | None = None  # the later rectification by differences to rectify or void instead
    sources: list[InvoiceRef] = []  # the traceability document covered by this REAGP receipt
    converted_into: InvoiceRef | None = None  # the REAGP receipt that covers this document
    convertible: bool = False  # a traceability document that can still become a REAGP receipt
    replaces: InvoiceRef | None = None  # the ticket to an individual this VDA receipt replaces
    replaced_by: InvoiceRef | None = None  # the VDA receipt with the buyer's data that replaces this ticket
    suggested_company: CompanyRef | None = None  # tickets: the company of its contact, to convert to REAGP
    fiscal_data_changed: bool = False  # the company's fiscal data is no longer the one on the document
    current_fiscal_data: FiscalData | None = None  # the company's fiscal data today (documents to a company)
    history: list[InvoiceHistoryEntry] = []  # the story of the sale, newest first (only when reading one)
    delivery_notes: list[DeliveryNoteRef] = []  # the delivery notes this invoice groups


# ---------------------------------------------------------------- Delivery notes


class DeliveryNoteLineIn(BaseModel):
    """One line of a delivery note: product, quantity and price without VAT (the one the invoice will use)."""

    order_item_id: uuid.UUID | None = None  # line of the order being delivered
    product_id: uuid.UUID
    description: str = Field(min_length=1)
    unit: str = Field(min_length=1, max_length=20)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=4)


class DeliveryNoteCreate(BaseModel):
    """A delivery note to a company: existing (`company_id`) or new (`new_company`). The date defaults to today."""

    invoice_type: e.InvoiceType = e.InvoiceType.TRUFFLE
    delivery_date: date | None = None
    company_id: uuid.UUID | None = None
    new_company: NewInvoiceCompany | None = None
    order_id: uuid.UUID | None = None  # deliver this existing order of the company
    notes: str | None = None
    lines: list[DeliveryNoteLineIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_company(self):
        """Exactly one company: an existing one or a new one."""
        if (self.company_id is None) == (self.new_company is None):
            raise ValueError("Indica una empresa existente o los datos de una empresa nueva")
        return self


class DeliveryNoteLineOut(ORMModel):
    """A line of a delivery note as stored."""

    id: uuid.UUID
    product_id: uuid.UUID | None
    product_name: str | None
    species: str | None
    description: str
    unit: str
    quantity: Decimal
    unit_price: Decimal


class DeliveryNoteOrderRef(ORMModel):
    """The order that a delivery note delivers."""

    id: uuid.UUID
    requested_at: datetime


class DeliveryNoteOrderIn(BaseModel):
    """The existing order to link a delivery note to."""

    order_id: uuid.UUID


class DeliveryNoteOut(ORMModel):
    """A delivery note with its lines, its total (no VAT) and the invoice that groups it, if any."""

    id: uuid.UUID
    invoice_type: e.InvoiceType
    company_id: uuid.UUID
    order_id: uuid.UUID | None
    order: DeliveryNoteOrderRef | None = None
    delivery_date: date
    customer_name: str | None
    customer_tax_id: str | None
    customer_address: str | None
    notes: str | None
    created_by: str | None
    created_at: datetime
    items: list[DeliveryNoteLineOut]
    total: Decimal = Decimal("0")
    invoice: InvoiceRef | None = None  # None while pending


class DeliveryNotesInvoiceIn(BaseModel):
    """Pending delivery notes of one company to invoice together. The issue date defaults to today."""

    delivery_note_ids: list[uuid.UUID] = Field(min_length=1)
    issue_date: date | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _no_repeats(self):
        """Each delivery note once."""
        if len(set(self.delivery_note_ids)) != len(self.delivery_note_ids):
            raise ValueError("Hay hojas de entrega repetidas")
        return self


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
    product_species: str | None = None
    product_description: str | None = None
    quantity: Decimal
    unit: str
    notes: str | None
    agreed_unit_price_after_tax: Decimal | None

    @model_validator(mode="before")
    @classmethod
    def _product_name(cls, value):
        """Fill the product name, species and description from the related product when built from an ORM object."""
        if hasattr(value, "product"):
            return {
                "id": value.id, "product_id": value.product_id, "product_name": value.product.name,
                "product_species": value.product.species, "product_description": value.product.description,
                "quantity": value.quantity, "unit": value.unit, "notes": value.notes,
                "agreed_unit_price_after_tax": value.agreed_unit_price_after_tax,
            }
        return value


class InvoiceContactIn(BaseModel):
    """Contact of a receipt to an individual; null removes it."""

    contact_id: uuid.UUID | None


class InvoicePaymentIn(BaseModel):
    """Whether an invoice has been paid; when paid, optionally how and when (default: now)."""

    paid: bool
    method: e.PaymentMethod | None = None
    paid_at: datetime | None = None


class PaymentIn(BaseModel):
    """A payment received against a document (it may be partial)."""

    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    paid_at: datetime | None = None  # default: now
    method: e.PaymentMethod | None = None
    reference: str | None = Field(default=None, max_length=200)


class PaymentMethodIn(BaseModel):
    """How a payment already recorded was made."""

    method: e.PaymentMethod | None


class PaymentOut(ORMModel):
    """A payment as stored."""

    id: uuid.UUID
    amount: Decimal
    paid_at: datetime
    method: e.PaymentMethod | None
    reference: str | None


class ReceivableOut(BaseModel):
    """A document with something still to collect."""

    id: uuid.UUID
    invoice_number: str | None
    customer_name: str | None
    company_id: uuid.UUID | None
    contact: ContactRef | None = None  # who took a receipt to an individual
    issue_date: date | None
    due_date: date | None
    days_overdue: int  # 0 when not due yet
    outstanding: Decimal


class AgingBucket(BaseModel):
    """What is owed, grouped by how late it is."""

    label: str
    total: Decimal
    count: int


class ReceivablesOut(BaseModel):
    """Everything still to collect: by lateness and document by document (most overdue first)."""

    total: Decimal
    overdue_total: Decimal
    buckets: list[AgingBucket]
    invoices: list[ReceivableOut]


class InvoiceEmailStatusIn(BaseModel):
    """Whether an invoice counts as sent, set by hand (nothing is emailed)."""

    sent: bool


class LastPriceOut(BaseModel):
    """The latest price agreed with a customer for a product."""

    product_id: uuid.UUID
    unit: str
    agreed_unit_price_after_tax: Decimal
    requested_at: datetime  # when that order was taken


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
    delivery_note: DeliveryNoteRef | None = None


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


# ---------------------------------------------------------------------- Notes agent


class NamedRef(BaseModel):
    """A record referenced by id with its readable name."""

    id: uuid.UUID
    name: str | None = None


class NoteToProcess(BaseModel):
    """A voice note claimed by the notes agent: everything the agent reads before calling tools."""

    execution_id: uuid.UUID
    interaction_id: uuid.UUID
    recorded_at: datetime
    # Voice note: its transcript; interaction typed by hand: its summary and notes
    transcript: str
    source: str = "nota_de_voz"
    # For an interaction typed by hand: type, direction and date as the user filled them in
    typed_by_hand: dict | None = None
    today: date
    weekday: str
    calendar: str
    company: NamedRef | None = None
    contact: NamedRef | None = None
    # The agent's earlier question and the user's answer, when the note comes back after asking
    question: dict | None = None
    answer: str | None = None
    # What earlier runs already did on this note (do not repeat it)
    previous_actions: list[dict] = Field(default_factory=list)
    dry_run: bool = False


class NoteAgentClaimOut(BaseModel):
    """Notes claimed for one run of the notes agent."""

    released_stale: int
    notes: list[NoteToProcess]


class ToolSpecOut(BaseModel):
    """A tool the notes agent can call."""

    name: str
    description: str
    level: str
    input_schema: dict


class ToolCallIn(BaseModel):
    """One tool call of the notes agent."""

    input: dict = Field(default_factory=dict)
    reasoning: str | None = None


class NoteAgentFinishIn(BaseModel):
    """The agent's summary of what it did with a note and what is left to decide."""

    summary: str = Field(min_length=1)


class NoteAgentReleaseIn(BaseModel):
    """Why a run gives a note back without finishing it."""

    reason: str | None = None


class NoteAgentFinishOut(BaseModel):
    """State of a note and its run once closed."""

    interaction_id: uuid.UUID
    processing_status: e.ProcessingStatus
    execution_status: e.AgentStatus


class NoteAnswerIn(BaseModel):
    """The user's answer to the question the agent asked about a note."""

    answer: str = Field(min_length=1)


class TaskIn(BaseModel):
    """A task typed by hand."""

    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    due_date: date | None = None
    company_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None


class TaskUpdate(BaseModel):
    """Manual change of a task; what it is about (customer, order or invoice) stays the same."""

    title: str | None = Field(None, max_length=300)
    description: str | None = None
    due_date: date | None = None


class TaskOut(ORMModel):
    """A task as returned by the API."""

    id: uuid.UUID
    kind: e.TaskKind
    title: str
    description: str | None
    due_date: date | None
    status: e.TaskStatus
    company_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    order_id: uuid.UUID | None
    invoice_id: uuid.UUID | None
    interaction_id: uuid.UUID | None
    created_by_agent: bool
    closed_at: datetime | None
    closed_reason: e.TaskCloseReason | None
    created_at: datetime
    company: CompanyRef | None
    contact: ContactRef | None


class CompanyFactIn(BaseModel):
    """A fact of "Lo que hay que saber" typed by hand."""

    topic: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1)


class CompanyFactUpdate(BaseModel):
    """Manual change of a fact."""

    topic: str | None = Field(default=None, min_length=1, max_length=100)
    text: str | None = Field(default=None, min_length=1)


class CompanyFactOut(ORMModel):
    """A fact of "Lo que hay que saber" as returned by the API."""

    id: uuid.UUID
    company_id: uuid.UUID
    topic: str
    position: int
    text: str
    source_interaction_id: uuid.UUID | None
    created_by_agent: bool
    seen_at: datetime | None
    archived_at: datetime | None
    created_at: datetime


class CompanyFactsOut(BaseModel):
    """The facts of a company and the topics in use in the CRM (to suggest them)."""

    facts: list[CompanyFactOut]
    known_topics: list[str]


class AgentProposalOut(ORMModel):
    """An action the notes agent proposed, waiting for the user."""

    id: uuid.UUID
    interaction_id: uuid.UUID | None
    tool: str
    input: dict
    reasoning: str | None
    status: e.ProposalStatus
    created_at: datetime
    description: str = ""


class AgentActionOut(ORMModel):
    """One thing the notes agent did with a note."""

    id: uuid.UUID
    tool: str
    input: dict
    result: dict | None
    reasoning: str | None
    target_table: str | None
    target_id: uuid.UUID | None
    dry_run: bool
    created_at: datetime
