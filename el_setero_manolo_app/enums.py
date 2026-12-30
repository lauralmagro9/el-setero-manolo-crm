"""Allowed values for the enumerated fields.

Member names are in English (code); the stored values stay in Spanish, as defined
in the data model spreadsheet.
"""

from enum import StrEnum


class Role(StrEnum):
    """Role a company plays for the business."""

    CUSTOMER = "Cliente"
    SUPPLIER = "Proveedor"


class CompanyType(StrEnum):
    """Kind of business a company is."""

    RESTAURANT = "restaurante"
    GREENGROCER = "frutería"
    SHOP = "tienda"
    SUPERMARKET = "supermercado"
    DISTRIBUTOR = "distribuidor"
    CATERING = "catering"
    CANTEEN = "comedor"


class CustomerStatus(StrEnum):
    """Commercial status of a company as a customer."""

    TO_CONTACT = "Por contactar"  # on the radar, nobody has talked to it yet
    CONTACTED = "Contactado"
    NOT_INTERESTED = "Nada interesado"
    SLIGHTLY_INTERESTED = "Poco interesado"
    INTERESTED = "Interesado"
    VERY_INTERESTED = "Muy interesado"
    CUSTOMER = "Cliente"
    LOST = "Perdido"


class SupplierStatus(StrEnum):
    """Status of a company as a supplier."""

    CONTACTED = "Contactado"
    ACTIVE = "Activo"
    INACTIVE = "Inactivo"


class ContactSection(StrEnum):
    """Block of the contacts page a contact is listed in (one can be in several)."""

    COMPANIES = "empresas"
    PRIVATE = "particulares"
    SUPPLIERS = "proveedores"


class InteractionType(StrEnum):
    """Kind of interaction with a company."""

    CALL = "Llamada"
    MEETING = "Reunión en persona"
    WHATSAPP = "WhatsApp"
    EMAIL = "Correo"
    OTHER = "Otro"


class Direction(StrEnum):
    """Who started the interaction."""

    INBOUND = "Entrante"
    OUTBOUND = "Saliente"


class InteractionSource(StrEnum):
    """Channel through which the interaction entered the system."""

    WHATSAPP = "whatsapp"
    EMAIL = "correo"
    CALL = "llamada"
    VOICE_NOTE = "nota_de_voz"
    MANUAL = "manual"


class ProcessingStatus(StrEnum):
    """Processing state of an interaction; a pending one wakes the agent."""

    PENDING = "pendiente"
    PROCESSING = "procesando"
    PROCESSED = "procesada"
    NEEDS_ANSWER = "requiere_respuesta"  # the agent asked the user and waits for the answer
    ERROR = "error"


class ProductFormat(StrEnum):
    """Presentation format of a product."""

    FRESH = "Fresco"
    FROZEN = "Congelado"
    DEHYDRATED = "Deshidratado"


class OrderStatus(StrEnum):
    """Lifecycle state of an order."""

    NEW = "Nuevo"
    NEGOTIATING_PRICE = "Acordando precio"
    AWAITING_CONFIRMATION = "Esperando confirmación"
    CONFIRMED = "Confirmado"
    DELIVERED = "Entregado"
    CANCELLED = "Cancelado"


class InvoiceStatus(StrEnum):
    """Stored invoice states. 'Paid' and 'overdue' are derived (see view invoice_balance)."""

    DRAFT = "borrador"
    ISSUED = "emitida"
    VOIDED = "anulada"
    # A traceability document later covered by a REAGP receipt: kept, but the receipt is the one that counts
    CONVERTED = "convertido"
    # Replaced by a rectifying document: kept, but the rectifying one is the one that counts
    RECTIFIED = "rectificada"
    # A ticket to an individual replaced by a VDA receipt with the buyer's data (when it became a REAGP receipt)
    SUBSTITUTED = "sustituido"


# Stored states whose document no longer counts as a sale (another one replaced it, or it was voided)
NOT_COUNTED_STATUSES = (
    InvoiceStatus.DRAFT, InvoiceStatus.VOIDED, InvoiceStatus.CONVERTED, InvoiceStatus.RECTIFIED,
    InvoiceStatus.SUBSTITUTED,
)
# Stored states of the documents that are final: shown in the invoices list (the others in their history)
FINAL_STATUSES = (InvoiceStatus.ISSUED, InvoiceStatus.VOIDED)


class InvoiceType(StrEnum):
    """Series an invoice belongs to (those in [invoicing] enabled_types can be issued)."""

    VDA = "VDA"
    AGRARIAN = "Agrario"
    COMPANY = "Empresa"
    # Invoices of truffles issued by the SL (see [invoicing.issuers.Trufa]): L-26-0001, 4 % VAT
    TRUFFLE = "Trufa"


class RectificationType(StrEnum):
    """How a rectifying document corrects the original one.

    By substitution it replaces it completely (the original becomes "rectificada"): used when the
    customer's fiscal data changes. By differences it holds only the adjustment (positive or negative
    quantities) and both documents count: used when only prices or quantities change.
    """

    SUBSTITUTION = "sustitucion"
    DIFFERENCES = "diferencias"


class BuyerType(StrEnum):
    """Who buys in a VDA receipt: an individual (plain receipt) or a company (REAGP receipt)."""

    INDIVIDUAL = "particular"
    COMPANY = "empresa"


class PaymentFilter(StrEnum):
    """Payment state a list of invoices can be filtered by."""

    PENDING = "pending"  # something still to collect, overdue or not
    OVERDUE = "overdue"
    PAID = "paid"


class EmailStatus(StrEnum):
    """Whether the invoice PDF has been emailed."""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class PaymentMethod(StrEnum):
    """How a payment was made."""

    TRANSFER = "transferencia"
    CASH = "efectivo"
    CARD = "tarjeta"
    BIZUM = "bizum"
    OTHER = "otro"


class AllocationStatus(StrEnum):
    """State of a lot allocation to an order line."""

    RESERVED = "reservada"
    CONSUMED = "consumida"
    RELEASED = "liberada"


class AdjustmentReason(StrEnum):
    """Why stock was removed from a lot."""

    SHRINKAGE = "merma"
    EXPIRED = "caducado"
    SAMPLE = "muestra"
    GIFT = "regalo"
    INVENTORY_ERROR = "error de inventario"
    OTHER = "otro"


class AgentStatus(StrEnum):
    """Outcome of an agent execution."""

    SUCCESS = "correcta"
    ERROR = "error"
    NEEDS_REVIEW = "requiere_revisión"


class AlertType(StrEnum):
    """Kind of alert raised by an agent."""

    INSUFFICIENT_STOCK = "stock_insuficiente"
    EXPIRING_LOT = "lote_por_caducar"
    LOW_STOCK = "stock_bajo"
    NOTE_NEEDS_REVIEW = "nota_en_revision"
    MISSING_DELIVERY_DATE = "pedido_sin_fecha_entrega"
    NOTE_PROCESSED = "nota_procesada"
    INCOMPLETE_ORDER = "pedido_incompleto"
    OVERDUE_PAYMENT = "cobro_vencido"


class AlertSeverity(StrEnum):
    """How urgent an alert is."""

    INFO = "info"
    WARNING = "aviso"
    CRITICAL = "critico"


class OrderDraftStatus(StrEnum):
    """State of an order the agent could not complete by itself."""

    PENDING = "pendiente"
    COMPLETED = "completada"
    DISCARDED = "descartada"


class TaskKind(StrEnum):
    """What a task is about; some kinds close by themselves (see services/tasks.py)."""

    FREE = "libre"
    CREATE_INVOICE = "crear_factura"  # closes when an invoice of its order is issued
    RECORD_PAYMENT = "registrar_cobro"  # closes when its invoice is fully paid
    FOLLOW_UP = "seguimiento"


class TaskStatus(StrEnum):
    """State of a task."""

    PENDING = "pendiente"
    DONE = "hecha"
    DISMISSED = "descartada"


class TaskCloseReason(StrEnum):
    """How a task was closed."""

    MANUAL = "manual"
    AUTOMATIC = "automatica"
    IGNORED = "ignorada"


class ProposalStatus(StrEnum):
    """State of an action the agent proposed and the user has to confirm."""

    PENDING = "pendiente"
    APPLIED = "aplicada"
    DISCARDED = "descartada"


class MemoExportStatus(StrEnum):
    """Whether a voice memo has already been handed over to the daily processing task."""

    PENDING = "pendiente"
    EXPORTED = "exportada"


class ArticleStatus(StrEnum):
    """Where a blog article is: being recorded, ready for the daily task, or already sent to WordPress."""

    DRAFT = "borrador"
    FINISHED = "terminado"
    PUBLISHED = "publicado"


class CommunicationChannel(StrEnum):
    """Channel through which a contact wants to receive the regular updates."""

    WHATSAPP = "whatsapp"
    EMAIL = "correo"


class PreferenceStatus(StrEnum):
    """Whether a contact receives the regular updates through a channel."""

    ACTIVE = "activa"
    PAUSED = "pausada"
    UNSUBSCRIBED = "baja"  # kept (not deleted) as proof that they asked to stop


class ConsentSource(StrEnum):
    """How a contact agreed to receive the regular updates."""

    VERBAL = "verbal"
    WHATSAPP = "whatsapp"
    EMAIL = "correo"
    FORM = "formulario"
    OTHER = "otro"
