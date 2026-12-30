/** Values accepted by the API (they mirror enums.py; the stored values are Spanish). */
export const ROLES = ['Cliente', 'Proveedor'] as const
export const COMPANY_TYPES = [
  'restaurante', 'frutería', 'tienda', 'supermercado', 'distribuidor', 'catering', 'comedor',
] as const
export const CUSTOMER_STATUSES = [
  'Por contactar', 'Contactado', 'Nada interesado', 'Poco interesado', 'Interesado', 'Muy interesado', 'Cliente', 'Perdido',
] as const
export const SUPPLIER_STATUSES = ['Contactado', 'Activo', 'Inactivo'] as const
export const INTERACTION_TYPES = ['Llamada', 'Reunión en persona', 'WhatsApp', 'Correo', 'Otro'] as const
export const DIRECTIONS = ['Entrante', 'Saliente'] as const
export const PROCESSING_STATUSES = ['pendiente', 'procesando', 'procesada', 'requiere_respuesta', 'error'] as const

export type Role = (typeof ROLES)[number]
export type CompanyType = (typeof COMPANY_TYPES)[number]
export type CustomerStatus = (typeof CUSTOMER_STATUSES)[number]
export type SupplierStatus = (typeof SUPPLIER_STATUSES)[number]
export type InteractionType = (typeof INTERACTION_TYPES)[number]
export type Direction = (typeof DIRECTIONS)[number]
export type ProcessingStatus = (typeof PROCESSING_STATUSES)[number]

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface CompanyRef { id: string; name: string }
export interface ContactRef { id: string; first_name: string; last_name: string | null }

export type ContactSection = 'empresas' | 'particulares' | 'proveedores'

export interface PrimaryContact { id: string; first_name: string; last_name: string | null; phone: string | null }

export interface Company {
  id: string
  name: string
  tax_id: string | null
  billing_name: string | null
  billing_address: string | null
  website: string | null
  phone: string | null
  email: string | null
  address: string | null
  city: string | null
  region: string | null
  country: string | null
  roles: Role[]
  type: CompanyType[]
  customer_status: CustomerStatus | null
  supplier_status: SupplierStatus | null
  description: string | null
  payment_terms_days: number | null // empty: the default terms
  preferred_payment_method: PaymentMethod | null
  /** Created by the notes agent and not checked yet. */
  pending_review: boolean
  /** How the customer is going, rewritten by the notes agent with each note. */
  agent_summary: string | null
  agent_summary_at: string | null
  primary_contact: PrimaryContact | null
}

export interface Contact {
  id: string
  company_id: string | null // null: private customer
  first_name: string
  last_name: string | null
  position: string | null
  phone: string | null
  email: string | null
  is_primary: boolean
  // With a company: the company's status (read-only here); without: the private customer's own
  customer_status: CustomerStatus | null
  supplier_status: SupplierStatus | null
  tax_id: string | null // private customer only
  billing_address: string | null // private customer only
  summary: string | null
  /** Created by the notes agent and not checked yet. */
  pending_review: boolean
  company: CompanyRef | null
}

export interface StatusChange {
  field: 'customer_status' | 'supplier_status'
  old_value: string | null
  new_value: string | null
  changed_at: string
  created_by: string | null
}

export interface CompanyDetail extends Company { contacts: Contact[]; status_changes: StatusChange[] }

/** A company or a private customer in the pipeline. */
export interface PipelineCard {
  kind: 'empresa' | 'particular'
  id: string
  name: string
  city: string | null
  phone: string | null
  customer_status: CustomerStatus
}

export interface Interaction {
  id: string
  company_id: string | null
  contact_id: string | null
  occurred_at: string
  type: InteractionType
  direction: Direction | null
  summary: string | null
  notes: string | null
  source: string
  transcript: string | null
  processing_status: ProcessingStatus
  created_by: string | null
  company: CompanyRef | null
  contact: ContactRef | null
  /** A complaint or problem (marked by the notes agent or by hand). */
  is_incident: boolean
  /** What the notes agent asked about this note, and the user's answer. */
  agent_question: AgentQuestion | null
  agent_answer: string | null
}

export interface AgentQuestion { question: string; options: string[] }

/** A personal voice memo (outside the CRM); only its transcript is kept. */
export interface VoiceMemo {
  id: string
  recorded_at: string
  transcript: string
  export_status: 'pendiente' | 'exportada'
  exported_at: string | null
  created_by: string | null
}

export type ArticleStatus = 'borrador' | 'terminado' | 'publicado'

/** One transcribed recording of a blog article. */
export interface ArticleRecording {
  id: string
  position: number
  recorded_at: string
  transcript: string
}

/** A blog article: recordings and a photo while drafting, then the WordPress post it became. */
export interface Article {
  id: string
  status: ArticleStatus
  created_at: string
  finished_at: string | null
  published_at: string | null
  wp_post_id: number | null
  wp_post_link: string | null
  merged: boolean
  has_image: boolean
  image_filename: string | null
  recordings: ArticleRecording[]
}

export interface LotAlert {
  lot_id: string
  product_name: string
  lot_code: string
  expiry_date: string | null
  available_quantity: string
  status: string
}

export const INVOICE_TYPES = ['VDA', 'Agrario', 'Empresa', 'Trufa'] as const
export type InvoiceType = (typeof INVOICE_TYPES)[number]
export type EmailStatus = 'pending' | 'sent' | 'failed'
/** Who buys in a VDA receipt: an individual (ticket without customer data) or a company. */
export const BUYER_TYPES = ['particular', 'empresa'] as const
export type BuyerType = (typeof BUYER_TYPES)[number]

export const PRODUCT_FORMATS = ['Fresco', 'Congelado', 'Deshidratado'] as const
export type ProductFormat = (typeof PRODUCT_FORMATS)[number]

export interface Product {
  id: string
  name: string
  species: string | null
  format: ProductFormat
  family: string | null // one of the configured families (setas, trufa...)
  description: string | null
  base_unit: string
  is_active: boolean
  tax_rate: string // fraction: 0.10 = 10 %
  target_net_margin: string // fraction
  aliases: string[] // other names customers use (the order agent matches them)
}

export interface InvoiceTotals {
  line_amounts: string[]
  taxable_base: string
  vat_rate: string
  vat_amount: string
  compensation_rate: string // REAGP flat-rate compensation (added)
  compensation_amount: string
  withholding_rate: string // IRPF withholding (subtracted)
  withholding_amount: string
  total: string
}

export interface InvoiceLine {
  id: string
  product_id: string | null
  product_name: string | null
  species: string | null
  description: string
  unit: string
  quantity: string
  unit_price: string
  tax_rate: string
}

/** A line as it stands once the rectifications by differences are applied (not stored as such). */
export type CurrentLine = Omit<InvoiceLine, 'id'>

/** By substitution the rectifying document replaces the original; by differences it only holds the adjustment. */
export type RectificationType = 'sustitucion' | 'diferencias'

export interface Invoice {
  id: string
  order_id: string | null
  contact: ContactRef | null // only receipts to an individual
  paid: boolean
  invoice_number: string | null
  traceability_number: string | null
  invoice_type: InvoiceType
  issue_date: string | null
  operation_date: string | null
  status: InvoiceStatus
  company_id: string | null
  customer_name: string | null
  customer_tax_id: string | null
  customer_address: string | null
  buyer_type: BuyerType | null
  compensation_rate: string | null
  withholding_rate: string | null
  notes: string | null
  email_status: EmailStatus
  email_recipient: string | null
  email_sent_at: string | null
  email_error: string | null
  created_by: string | null
  items: InvoiceLine[]
  totals: InvoiceTotals | null
  due_date: string | null
  void_reason: string | null
  voided_at: string | null
  rectification_reason: string | null
  rectification_type: RectificationType | null // only on rectifying documents
  rectified_invoice: InvoiceRef | null // the document this one rectifies
  rectified_by: InvoiceRef | null // the document that replaces this one (by substitution)
  differences: InvoiceRef[] // issued rectifications by differences of this document
  current_items: CurrentLine[] | null // its lines with those differences applied, when it has any
  due_amount: string // what is collected on it: its total plus its rectifications by differences
  replaced_documents: InvoiceRef[] // a rectification by substitution: its original and its differences
  collected_on: InvoiceRef | null // a rectification by differences: the original it is collected on
  current_total: string | null // what the sale amounts to with every rectification by differences
  chain_end: InvoiceRef | null // the later rectification by differences to rectify or void instead
  sources: InvoiceRef[] // traceability documents covered by this REAGP receipt
  converted_into: InvoiceRef | null // the REAGP receipt that covers this document
  convertible: boolean // a traceability document that can still become a REAGP receipt
  replaces: InvoiceRef | null // the ticket to an individual this VDA receipt replaces
  replaced_by: InvoiceRef | null // the VDA receipt with the buyer's data that replaces this ticket
  suggested_company: CompanyRef | null // tickets: the company of its contact, for the REAGP receipt
  fiscal_data_changed: boolean // the company's fiscal data is no longer the one on the document
  current_fiscal_data: FiscalData | null // the company's fiscal data today
  history: InvoiceHistoryEntry[] // the story of the sale, newest first (only when reading one document)
  paid_amount: string
  outstanding_amount: string
  balance_status: string | null // also "pagada" and "vencida"
  payments: Payment[]
}

export const PAYMENT_METHODS = ['transferencia', 'efectivo', 'tarjeta', 'bizum', 'otro'] as const
export type PaymentMethod = (typeof PAYMENT_METHODS)[number]

export interface Payment {
  id: string
  amount: string
  paid_at: string
  method: PaymentMethod | null
  reference: string | null
}

export interface PaymentPayload {
  amount: string
  paid_at?: string | null
  method?: PaymentMethod | null
  reference?: string | null
}

export interface Receivable {
  id: string
  invoice_number: string | null
  customer_name: string | null
  company_id: string | null
  contact: ContactRef | null // who took a receipt to an individual
  issue_date: string | null
  due_date: string | null
  days_overdue: number // 0 when not due yet
  outstanding: string
}

export interface Receivables {
  total: string
  overdue_total: string
  buckets: { label: string; total: string; count: number }[]
  invoices: Receivable[]
}

/** Stored states of a document; "pagada" and "vencida" only exist in the balance view. */
export type InvoiceStatus = 'borrador' | 'emitida' | 'anulada' | 'convertido' | 'rectificada' | 'sustituido'

export const INVOICE_STATUS_LABELS: Record<InvoiceStatus, string> = {
  borrador: 'Borrador', emitida: 'Emitida', anulada: 'Anulada', convertido: 'Convertido a REAGP', rectificada: 'Rectificada',
  sustituido: 'Sustituido',
}

export interface InvoiceRef {
  id: string
  invoice_number: string | null
  status: InvoiceStatus
  traceability_number: string | null
}

/** Fiscal data of a customer: as printed on a document, or in the company record today. */
export interface FiscalData { name: string | null; tax_id: string | null; address: string | null }

/** An issued document whose company changed its fiscal data since: to rectify or to dismiss. */
export interface FiscalChangeAlert {
  invoice: InvoiceRef
  issue_date: string | null
  company_id: string
  company_name: string
  printed: FiscalData // the data on the document
  current: FiscalData // the data of the company today
}

/** How an earlier document led to a later one. */
/** What a document is in the story of a sale. */
export type DocumentKind =
  | 'recibo_vda' | 'recibo_vda_empresa' | 'recibo_reagp' | 'rectificativo' | 'trazabilidad_rectificativa'
  | 'trazabilidad_propia' | 'otro'

/** How a document relates to an earlier one: it replaces it, rectifies it or has it as traceability document. */
export interface HistoryLink {
  relation: 'sustituye' | 'rectifica' | 'trazabilidad' | 'emitido_con'
  id: string | null // null: a traceability number issued with a receipt, not a document of its own
  invoice_number: string | null
}

/** One document of the story of a sale. */
export interface InvoiceHistoryEntry {
  id: string | null // null: a traceability number issued with a receipt (kind trazabilidad_propia)
  invoice_number: string | null
  traceability_number: string | null
  status: InvoiceStatus
  issue_date: string | null
  kind: DocumentKind
  rectification_type: RectificationType | null
  current: boolean // the document being read
  links: HistoryLink[] // relations to earlier documents
}

/** The traceability document to cover with a REAGP receipt (and the company, when it was to an individual). */
export interface ConvertPayload {
  source_id: string
  company_id?: string | null
  issue_date?: string | null
  notes?: string | null
}

export interface RectifyPayload {
  reason: string
  lines: InvoiceLinePayload[]
  issue_date?: string | null
  notes?: string | null
  customer_name?: string | null // documents to a company: fiscal data of the rectifying one
  customer_tax_id?: string | null
  customer_address?: string | null
  vat_rate?: string | null // another VAT rate: rectifies by substitution
  update_client?: boolean // also save that data in the company record
}

export interface InvoiceConfig {
  enabled_types: InvoiceType[]
  vat_rate: string
  vat_rates: Partial<Record<InvoiceType, string>>
  base_price_types: InvoiceType[] // series whose orders are agreed without VAT
  vat_options: string[] // rates an issued invoice can be corrected to
  compensation_rate: string // REAGP receipts (VDA to a company)
  withholding_rate: string
  weight_unit: string // unit every line of a REAGP receipt must use
  email_enabled: boolean // when false the send buttons are disabled
  delivery_note_types: InvoiceType[] // series whose sales can go first on a delivery note
}

export interface InvoiceLinePayload {
  order_item_id?: string | null // line of the order being invoiced
  product_id: string
  description: string
  unit: string
  quantity: string
  unit_price?: string | null // base price (before VAT and REAGP amounts)
  final_unit_price?: string | null // what the customer pays per unit: the server works out the base
}

export interface PreviewLinePayload { quantity: string; unit_price?: string | null; final_unit_price?: string | null }

/** A company created together with the invoice; every billing field is mandatory. */
export interface NewCompanyPayload {
  name: string
  roles: Role[]
  type: CompanyType[]
  billing_name: string
  billing_address: string
  tax_id: string
  [field: string]: unknown
}

/** Either `company_id` (existing company) or `new_company` (created with the invoice). */
export interface InvoicePayload {
  invoice_type: InvoiceType
  buyer_type?: BuyerType // 'particular': VDA ticket without company
  reagp?: boolean // REAGP receipt, always to a company
  traceability?: boolean // only REAGP: also issue the traceability document
  issue_date?: string | null
  operation_date?: string | null
  company_id?: string | null
  new_company?: NewCompanyPayload | null
  order_id?: string | null // invoice this existing order
  contact_id?: string | null // only receipts to an individual
  notes?: string | null
  lines: InvoiceLinePayload[]
}

/** A delivery note ("hoja de entrega"): no number and no VAT; `invoice` is null while pending. */
export interface DeliveryNote {
  id: string
  invoice_type: InvoiceType
  company_id: string
  order_id: string | null // the order it delivers
  order: { id: string; requested_at: string } | null
  delivery_date: string
  customer_name: string | null
  customer_tax_id: string | null
  customer_address: string | null
  notes: string | null
  created_by: string | null
  created_at: string
  items: { id: string; product_id: string | null; product_name: string | null; species: string | null; description: string; unit: string; quantity: string; unit_price: string }[]
  total: string // without VAT
  invoice: InvoiceRef | null
}

/** Either `company_id` (existing company) or `new_company`; prices without VAT. */
export interface DeliveryNotePayload {
  invoice_type: InvoiceType
  delivery_date?: string | null
  company_id?: string | null
  new_company?: NewCompanyPayload | null
  order_id?: string | null // deliver this existing order
  notes?: string | null
  lines: { order_item_id?: string | null; product_id: string; description: string; unit: string; quantity: string; unit_price: string }[]
}

/** Delivered orders from `start` to today. */
export interface SalesPeriod {
  start: string
  total: string // revenue of the documents that count: base + REAGP compensation
  documents: number
  undocumented_orders: number // delivered orders of the period without document yet
}

/** Kilos of a product, of a customer or of a product bought by a customer. */
export interface KilosRow {
  product: string | null
  customer: string | null
  company_id: string | null
  contact_id: string | null // individuals only
  sold: string // invoiced or handed over
  ordered: string // orders still to be delivered
}

export interface Analytics {
  start: string
  end: string
  revenue: string
  documents: number
  kilos: { sold: string; ordered: string; by_product: KilosRow[]; by_customer: KilosRow[]; by_product_customer: KilosRow[] }
  conversion_rate: string | null
  avg_days_to_customer: string | null
  avg_days_to_pay: string | null
}

export interface SalesSummary {
  week: SalesPeriod
  month: SalesPeriod
  outstanding_total: string
  outstanding_invoices: number
  undelivered_total: string
  undelivered_orders: number
  undelivered_missing_price: number
}

export interface Dashboard {
  customers_by_status: { customer_status: CustomerStatus; count: number }[]
  interactions_short_window: number
  interactions_long_window: number
  short_window_days: number
  long_window_days: number
  pending_interactions: number
  unassigned_voice_notes: number
  expiring_lots: LotAlert[]
  low_stock_lots: LotAlert[]
  recent_interactions: Interaction[]
}

export const ALERT_TYPES = ['stock_insuficiente', 'lote_por_caducar', 'stock_bajo', 'nota_en_revision', 'pedido_sin_fecha_entrega', 'nota_procesada', 'pedido_incompleto', 'cobro_vencido'] as const
export type AlertType = (typeof ALERT_TYPES)[number]
export type AlertSeverity = 'info' | 'aviso' | 'critico'

export const ALERT_TYPE_LABELS: Record<AlertType, string> = {
  stock_insuficiente: 'Stock insuficiente',
  lote_por_caducar: 'Lote por caducar',
  stock_bajo: 'Poco stock',
  nota_en_revision: 'Nota por revisar',
  pedido_sin_fecha_entrega: 'Pedido sin fecha de entrega',
  nota_procesada: 'Nota procesada',
  pedido_incompleto: 'Pedido incompleto',
  cobro_vencido: 'Cobro vencido',
}

/** An alert raised by an agent (`data.suggested_companies` lists who to offer an expiring lot to). */
export interface Alert {
  id: string
  type: AlertType
  severity: AlertSeverity
  message: string
  product_id: string | null
  lot_id: string | null
  company_id: string | null
  order_id: string | null
  interaction_id: string | null
  data: {
    suggested_companies?: { company_id: string; name: string; reason: string }[]
    draft_id?: string; reason?: string | null
    company_name?: string | null; contact_id?: string | null; contact_name?: string | null
    question?: string; options?: string[]
    invoice_id?: string // overdue payments
  } | null
  read_at: string | null
  created_at: string
}

/** Result of processing the pending voice notes. */
export interface OrderAgentRun {
  processed: number
  orders_created: number
  needs_review: number
  errors: number
}


export const ORDER_STATUSES = [
  'Nuevo', 'Acordando precio', 'Esperando confirmación', 'Confirmado', 'Entregado', 'Cancelado',
] as const
export type OrderStatus = (typeof ORDER_STATUSES)[number]

export interface OrderItem {
  id: string
  product_id: string
  product_name: string
  product_species: string | null
  product_description: string | null
  quantity: string
  unit: string
  notes: string | null
  agreed_unit_price_after_tax: string | null
}

/** Latest price agreed with a customer for a product. */
export interface LastPrice {
  product_id: string
  unit: string
  agreed_unit_price_after_tax: string
  requested_at: string
}

export interface Order {
  id: string
  company_id: string | null // null: receipt to an individual
  invoices: { id: string; invoice_number: string | null; paid: boolean }[]
  delivery_note: { id: string; delivery_date: string } | null // set when it was delivered with a delivery note
  contact_id: string | null
  requested_at: string
  requested_delivery_date: string | null
  status: OrderStatus
  notes: string | null
  source_interaction_id: string | null
  created_by_agent: boolean
  created_by: string | null
  company: CompanyRef | null
  contact: ContactRef | null
  items: OrderItem[]
}

/** A line of a draft; every field may be unknown yet (`product_name` is what the customer said). */
export interface DraftItem {
  product_id: string | null
  product_name: string | null
  quantity: string | null
  unit: string | null
}

/** An order found in a voice note with data missing: the user completes it and the order is created. */
export interface OrderDraft {
  id: string
  interaction_id: string | null
  company_id: string | null
  contact_id: string | null
  requested_delivery_date: string | null
  notes: string | null
  reason: string | null
  status: 'pendiente' | 'completada' | 'descartada'
  order_id: string | null
  items: DraftItem[]
  missing: string[]
  transcript: string | null
  company: CompanyRef | null
  contact: ContactRef | null
}

export type TaskKind = 'libre' | 'crear_factura' | 'registrar_cobro' | 'seguimiento'
export type TaskStatus = 'pendiente' | 'hecha' | 'descartada'

/** Something to do, tied to a customer, an order or an invoice (some close by themselves). */
export interface Task {
  id: string
  kind: TaskKind
  title: string
  description: string | null
  due_date: string | null
  status: TaskStatus
  company_id: string | null
  contact_id: string | null
  order_id: string | null
  invoice_id: string | null
  interaction_id: string | null
  created_by_agent: boolean
  closed_at: string | null
  closed_reason: 'manual' | 'automatica' | 'ignorada' | null
  created_at: string
  company: CompanyRef | null
  contact: ContactRef | null
}

/** One fact of "Lo que hay que saber" of a company. */
export interface CompanyFact {
  id: string
  company_id: string
  topic: string
  position: number
  text: string
  source_interaction_id: string | null
  created_by_agent: boolean
  seen_at: string | null
  archived_at: string | null
  created_at: string
}

export interface CompanyFacts { facts: CompanyFact[]; known_topics: string[] }

/** An action the notes agent proposed and that waits for the user. */
export interface AgentProposal {
  id: string
  interaction_id: string | null
  tool: string
  input: Record<string, unknown>
  reasoning: string | null
  status: 'pendiente' | 'aplicada' | 'descartada'
  created_at: string
  description: string
}

/** One thing the notes agent did with a note. */
export interface AgentAction {
  id: string
  tool: string
  input: Record<string, unknown>
  result: Record<string, unknown> | null
  reasoning: string | null
  target_table: string | null
  target_id: string | null
  dry_run: boolean
  created_at: string
}

export const COMMUNICATION_CHANNELS = ['whatsapp', 'correo'] as const
export type CommunicationChannel = (typeof COMMUNICATION_CHANNELS)[number]
export const PREFERENCE_STATUSES = ['activa', 'pausada', 'baja'] as const
export type PreferenceStatus = (typeof PREFERENCE_STATUSES)[number]
export const CONSENT_SOURCES = ['verbal', 'whatsapp', 'correo', 'formulario', 'otro'] as const
export type ConsentSource = (typeof CONSENT_SOURCES)[number]

/** How, from when and about what a contact wants the regular updates through one channel. */
export interface CommunicationPreference {
  id: string
  contact_id: string
  channel: CommunicationChannel
  interests: string[] // product families; empty: all of them
  starts_on: string | null // empty: from now on
  frequency: string
  status: PreferenceStatus
  consent_at: string | null
  consent_source: ConsentSource | null
  notes: string | null
  created_by_agent: boolean
  created_at: string
  contact: ContactRef
}

/** Configurable values of the preferences (settings.toml). */
export interface CommunicationOptions {
  families: string[]
  frequencies: string[]
  default_frequency: string
  require_consent: boolean
}
