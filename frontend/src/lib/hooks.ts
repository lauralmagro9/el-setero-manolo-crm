import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, apiBlob, qs } from './api'
import type {
  AgentAction, AgentProposal, CommunicationOptions, CommunicationPreference, CompanyFact, CompanyFacts, FiscalChangeAlert, Task,
  Alert, Analytics, Article, ArticleStatus, Company, CompanyDetail, Contact, ContactSection, ConvertPayload, CustomerStatus, Dashboard, DeliveryNote,
  DeliveryNotePayload, Interaction, Invoice,
  InvoiceConfig, InvoicePayload, InvoiceTotals, InvoiceType, LastPrice, Order, OrderAgentRun, OrderDraft, OrderStatus, Page, PaymentMethod, PaymentPayload, PipelineCard, PreviewLinePayload, Product, Receivables, RectifyPayload, SalesSummary, VoiceMemo,
} from './types'

export function useSalesSummary() {
  return useQuery({ queryKey: ['dashboard', 'sales'], queryFn: () => api<SalesSummary>('/dashboard/sales') })
}

/** Figures of the analysis page for a period (YYYY-MM-DD). */
export function useAnalytics(start: string, end: string) {
  return useQuery({
    queryKey: ['dashboard', 'analytics', start, end],
    queryFn: () => api<Analytics>(`/dashboard/analytics${qs({ start, end })}`),
    placeholderData: keepPreviousData,
  })
}

export function useDashboard() {
  return useQuery({ queryKey: ['dashboard'], queryFn: () => api<Dashboard>('/dashboard') })
}

export interface CompanyFilters {
  search?: string; role?: string; type?: string; customer_status?: string; city?: string
  page?: number; page_size?: number
}

export function useCompanies(filters: CompanyFilters, enabled = true) {
  return useQuery({
    queryKey: ['companies', filters],
    queryFn: () => api<Page<Company>>(`/companies${qs({ ...filters })}`),
    enabled,
    placeholderData: keepPreviousData,
  })
}

/** Every company and private customer of the pipeline (`kind` keeps only one of them). */
export function usePipeline(kind: PipelineCard['kind'] | '') {
  return useQuery({
    queryKey: ['pipeline', kind],
    queryFn: () => api<PipelineCard[]>(`/pipeline${qs({ kind })}`),
  })
}

export function useCompany(id: string | undefined) {
  return useQuery({
    queryKey: ['company', id],
    queryFn: () => api<CompanyDetail>(`/companies/${id}`),
    enabled: !!id,
  })
}

export function useContacts(
  params: { company_id?: string; section?: ContactSection; search?: string; page?: number; page_size?: number }, enabled = true,
) {
  return useQuery({
    queryKey: ['contacts', params],
    queryFn: () => api<Page<Contact>>(`/contacts${qs({ page_size: 100, ...params })}`),
    enabled,
    placeholderData: keepPreviousData,
  })
}

export interface InteractionFilters {
  company_id?: string; contact_id?: string; type?: string; processing_status?: string
  unassigned?: boolean; search?: string; page?: number; page_size?: number
}

export function useInteractions(filters: InteractionFilters, enabled = true) {
  return useQuery({
    queryKey: ['interactions', filters],
    queryFn: () => api<Page<Interaction>>(`/interactions${qs({ ...filters })}`),
    enabled,
    placeholderData: keepPreviousData,
  })
}

export interface VoiceMemoFilters {
  /** First day included (YYYY-MM-DD). */
  recorded_from?: string
  /** First day excluded (YYYY-MM-DD). */
  recorded_before?: string
  page?: number
}

/** Personal voice memos (outside the CRM), newest first, optionally limited to some days. */
export function useVoiceMemos(filters: VoiceMemoFilters = {}) {
  return useQuery({
    queryKey: ['voice-memos', filters],
    queryFn: () => api<Page<VoiceMemo>>(`/voice-memos${qs({ page_size: 25, ...filters })}`),
    placeholderData: keepPreviousData,
  })
}

export interface ArticleFilters {
  /** Only these statuses; every status when empty. */
  statuses?: ArticleStatus[]
  /** Publication date range, both days included (YYYY-MM-DD). */
  published_from?: string
  published_to?: string
  /** Text found in any recording. */
  search?: string
  page?: number
}

/** Blog articles, newest first, with the filters of the Borradores and Publicados screens. */
export function useArticles(filters: ArticleFilters = {}) {
  const { statuses = [], ...rest } = filters
  return useQuery({
    queryKey: ['articles', filters],
    queryFn: () => {
      const params = new URLSearchParams(qs({ page_size: 25, ...rest }).slice(1))
      statuses.forEach((s) => params.append('article_status', s))
      return api<Page<Article>>(`/articles?${params.toString()}`)
    },
    placeholderData: keepPreviousData,
  })
}

/** One blog article with its recordings. */
export function useArticle(id: string | undefined) {
  return useQuery({ queryKey: ['articles', id], queryFn: () => api<Article>(`/articles/${id}`), enabled: !!id })
}

/** The featured photo of an article as a Blob (null when it has none). */
export function useArticlePhoto(article: Article | undefined) {
  return useQuery({
    queryKey: ['article-photo', article?.id, article?.image_filename],
    queryFn: () => apiBlob(`/articles/${article?.id}/image`),
    enabled: !!article?.has_image,
  })
}

/** Small helper: a mutation that refreshes every cached listing afterwards. */
export function useApiMutation<TVars, TResult>(fn: (vars: TVars) => Promise<TResult>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => queryClient.invalidateQueries(),
  })
}

/** Products; the invoice form only offers the active ones. */
export function useProducts(options: { activeOnly?: boolean; search?: string } = {}) {
  const { activeOnly = true, search } = options
  return useQuery({
    queryKey: ['products', activeOnly, search ?? ''],
    queryFn: () => api<Product[]>(`/products${qs({ search, active_only: activeOnly ? undefined : 'false' })}`),
    placeholderData: keepPreviousData,
  })
}

export const saveProduct = (id: string | undefined, data: Partial<Product>) =>
  id
    ? api<Product>(`/products/${id}`, { method: 'PATCH', json: data })
    : api<Product>('/products', { method: 'POST', json: data })

export function useInvoiceConfig() {
  return useQuery({ queryKey: ['invoice-config'], queryFn: () => api<InvoiceConfig>('/invoices/config') })
}

/** A value that follows `value` after it stays unchanged for `delay` ms (to avoid a request per keystroke). */
export function useDebounced<T>(value: T, delay = 350): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(id)
  }, [value, delay])
  return debounced
}

/** Amounts computed by the server for some lines (the same calculation that is saved). */
export function useInvoiceTotals(lines: PreviewLinePayload[], invoiceType?: InvoiceType, reagp?: boolean) {
  const debounced = useDebounced(lines)
  return useQuery({
    queryKey: ['invoice-totals', invoiceType, reagp, debounced],
    queryFn: () => previewInvoice(debounced, invoiceType, reagp),
    enabled: debounced.length > 0,
    placeholderData: keepPreviousData,
  })
}

export interface InvoiceFilters {
  search?: string; email_status?: string; convertible?: string; company_id?: string
  payment?: string // pending, overdue or paid
  issued_from?: string; issued_to?: string // YYYY-MM-DD, both included
  page?: number; page_size?: number
}

export function useInvoices(filters: InvoiceFilters, enabled = true) {
  return useQuery({
    queryKey: ['invoices', filters],
    queryFn: () => api<Page<Invoice>>(`/invoices${qs({ ...filters })}`),
    enabled,
    placeholderData: keepPreviousData,
  })
}

/** One document with the history of the earlier ones that led to it. */
export function useInvoice(id?: string) {
  return useQuery({ queryKey: ['invoices', 'detail', id], queryFn: () => api<Invoice>(`/invoices/${id}`), enabled: !!id })
}

export const previewInvoice = (lines: PreviewLinePayload[], invoice_type?: InvoiceType, reagp?: boolean, vat_rate?: string) =>
  api<InvoiceTotals>('/invoices/preview', { method: 'POST', json: { lines, invoice_type, reagp, vat_rate } })

export const createInvoice = (data: InvoicePayload) =>
  api<Invoice>('/invoices', { method: 'POST', json: data })

export const setInvoiceContact = (id: string, contact_id: string | null) =>
  api<Invoice>(`/invoices/${id}/contact`, { method: 'PUT', json: { contact_id } })

export const setInvoicePaid = (id: string, paid: boolean, method?: PaymentMethod | null) =>
  api<Invoice>(`/invoices/${id}/payment`, { method: 'PUT', json: { paid, method: method ?? null } })

export const setInvoiceEmailStatus = (id: string, sent: boolean) =>
  api<Invoice>(`/invoices/${id}/email-status`, { method: 'PUT', json: { sent } })

export const resendInvoice = (id: string) => api<Invoice>(`/invoices/${id}/send`, { method: 'POST' })

/** Record a payment (possibly partial) of a document. */
export const addPayment = (id: string, data: PaymentPayload) =>
  api<Invoice>(`/invoices/${id}/payments`, { method: 'POST', json: data })

/** Correct how a payment was made. */
export const setPaymentMethod = (invoiceId: string, paymentId: string, method: PaymentMethod | null) =>
  api<Invoice>(`/invoices/${invoiceId}/payments/${paymentId}`, { method: 'PATCH', json: { method } })

export const deletePayment = (invoiceId: string, paymentId: string) =>
  api<Invoice>(`/invoices/${invoiceId}/payments/${paymentId}`, { method: 'DELETE' })

/** Issued documents whose company changed its fiscal data since (alerts of the home screen). */
export function useFiscalAlerts() {
  return useQuery({ queryKey: ['invoices', 'fiscal-alerts'], queryFn: () => api<FiscalChangeAlert[]>('/invoices/fiscal-alerts') })
}

/** "No rectificar esta factura": hide its alert until the company's fiscal data change again. */
export const dismissFiscalAlert = (id: string) =>
  api<void>(`/invoices/${id}/fiscal-alert/dismiss`, { method: 'POST' })

/** What is still to collect (from one company or from all), grouped by days overdue. */
export function useReceivables(companyId?: string) {
  return useQuery({
    queryKey: ['invoices', 'receivables', companyId],
    queryFn: () => api<Receivables>(`/invoices/receivables${qs({ company_id: companyId })}`),
  })
}

/** Cover traceability documents of one customer with a REAGP receipt. */
export const convertToReagp = (data: ConvertPayload) =>
  api<Invoice>('/invoices/convert', { method: 'POST', json: data })

/** Void an issued document: it keeps its number but no longer counts. */
export const voidInvoice = (id: string, reason: string) =>
  api<Invoice>(`/invoices/${id}/void`, { method: 'POST', json: { reason } })

/** Replace an issued document with a rectifying one. */
export const rectifyInvoice = (id: string, data: RectifyPayload) =>
  api<Invoice>(`/invoices/${id}/rectify`, { method: 'POST', json: data })

/** Download the PDF of an invoice (the API needs the token, so a plain link would not work). */
async function downloadFile(path: string, filename: string) {
  const blob = await apiBlob(path)
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

export const downloadInvoicePdf = (invoice: Invoice) =>
  downloadFile(`/invoices/${invoice.id}/pdf`, `${invoice.invoice_number ?? 'factura'}.pdf`)

/** Traceability document of a REAGP receipt (VDA to a company). */
export const downloadTraceabilityPdf = (invoice: Invoice) =>
  downloadFile(`/invoices/${invoice.id}/traceability`, `Trazabilidad-${invoice.traceability_number}.pdf`)

export interface DeliveryNoteFilters { company_id?: string; pending?: string; page?: number; page_size?: number }

/** Delivery notes, newest first; `pending: 'true'` only those not invoiced yet. */
export function useDeliveryNotes(filters: DeliveryNoteFilters) {
  return useQuery({
    queryKey: ['delivery-notes', filters],
    queryFn: () => api<Page<DeliveryNote>>(`/delivery-notes${qs({ ...filters })}`),
    placeholderData: keepPreviousData,
  })
}

export function useDeliveryNote(id: string | undefined) {
  return useQuery({ queryKey: ['delivery-notes', 'detail', id], queryFn: () => api<DeliveryNote>(`/delivery-notes/${id}`), enabled: !!id })
}

export const createDeliveryNote = (data: DeliveryNotePayload) =>
  api<DeliveryNote>('/delivery-notes', { method: 'POST', json: data })

/** Issue one invoice for pending delivery notes of the same company. */
export const invoiceDeliveryNotes = (data: { delivery_note_ids: string[]; issue_date?: string | null; notes?: string | null }) =>
  api<Invoice>('/delivery-notes/invoice', { method: 'POST', json: data })

/** Link a pending delivery note made without an order to the order it delivers. */
export const linkDeliveryNoteOrder = (id: string, orderId: string) =>
  api<DeliveryNote>(`/delivery-notes/${id}/order`, { method: 'PUT', json: { order_id: orderId } })

export const deleteDeliveryNote = (id: string) => api<void>(`/delivery-notes/${id}`, { method: 'DELETE' })

/** Its file is named after the date and the customer (without the characters a file name cannot have). */
export const downloadDeliveryNotePdf = (note: DeliveryNote) => {
  const customer = (note.customer_name ?? '').replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-+|-+$/g, '')
  return downloadFile(`/delivery-notes/${note.id}/pdf`, `${['Hoja-entrega', note.delivery_date, customer].filter(Boolean).join('-')}.pdf`)
}

/** City, province and country found in an address (all null when it cannot be resolved). */
export const parseAddress = (q: string) =>
  api<{ city: string | null; region: string | null; country: string | null }>(`/geocoding/address?q=${encodeURIComponent(q)}`)

export const saveCompany = (id: string | undefined, data: Partial<Company>) =>
  id
    ? api<CompanyDetail>(`/companies/${id}`, { method: 'PATCH', json: data })
    : api<CompanyDetail>('/companies', { method: 'POST', json: data })

export function useContact(id: string | undefined) {
  return useQuery({ queryKey: ['contacts', id], queryFn: () => api<Contact>(`/contacts/${id}`), enabled: !!id })
}

export const saveContact = (id: string | undefined, data: Partial<Contact>) =>
  id
    ? api<Contact>(`/contacts/${id}`, { method: 'PATCH', json: data })
    : api<Contact>('/contacts', { method: 'POST', json: data })

export const deleteContact = (id: string) => api<void>(`/contacts/${id}`, { method: 'DELETE' })

export const saveInteraction = (id: string | undefined, data: Record<string, unknown>) =>
  id
    ? api<Interaction>(`/interactions/${id}`, { method: 'PATCH', json: data })
    : api<Interaction>('/interactions', { method: 'POST', json: data })

export const moveCompany = (id: string, customer_status: CustomerStatus | null) =>
  api<Company>(`/companies/${id}/customer-status`, { method: 'PUT', json: { customer_status } })

/** Move a private customer (a company's contacts follow their company). */
export const moveContact = (id: string, customer_status: CustomerStatus | null) =>
  api<Contact>(`/contacts/${id}/customer-status`, { method: 'PUT', json: { customer_status } })

/** Alerts raised by the agents (only the unread ones by default). */
export function useAlerts(unreadOnly = true) {
  return useQuery({
    queryKey: ['alerts', unreadOnly],
    queryFn: () => api<Page<Alert>>(`/alerts${qs({ unread: unreadOnly, page_size: 50 })}`),
  })
}

/** Number of unread alerts, refreshed every minute, for the badge in the menu. */
export function useUnreadAlertCount() {
  return useQuery({
    queryKey: ['alerts', 'unread-count'],
    queryFn: () => api<{ unread: number }>('/alerts/unread-count'),
    refetchInterval: 60_000,
  })
}

export const markAlertRead = (id: string) => api<Alert>(`/alerts/${id}/read`, { method: 'POST' })
export const markAllAlertsRead = () => api<{ unread: number }>('/alerts/read-all', { method: 'POST' })
/** Retry the voice notes that are still pending (e.g. after a failure). */
export const processPendingNotes = () => api<OrderAgentRun>('/agents/process-pending', { method: 'POST' })


export interface OrderFilters {
  statuses?: OrderStatus[] // any of them; none: all
  company_id?: string; contact_id?: string; product_id?: string
  delivery_from?: string; delivery_to?: string // YYYY-MM-DD, both included
  page?: number; page_size?: number
}

export function useOrders(filters: OrderFilters) {
  return useQuery({
    queryKey: ['orders', filters],
    queryFn: () => {
      const { statuses = [], ...rest } = filters
      const params = new URLSearchParams(qs({ ...rest }).slice(1))
      statuses.forEach((s) => params.append('status', s))
      return api<Page<Order>>(`/orders?${params.toString()}`)
    },
    placeholderData: keepPreviousData,
  })
}

export function useOrder(id: string | null | undefined) {
  return useQuery({ queryKey: ['order', id], queryFn: () => api<Order>(`/orders/${id}`), enabled: !!id })
}

/** Latest price of each product for a company or, without it, a private customer. */
export function useLastPrices(filters: { company_id?: string; contact_id?: string; exclude_order_id?: string }) {
  return useQuery({
    queryKey: ['orders', 'last-prices', filters],
    queryFn: () => api<LastPrice[]>(`/orders/last-prices${qs({ ...filters })}`),
    enabled: !!(filters.company_id || filters.contact_id),
  })
}

export function useInteraction(id: string | null | undefined) {
  return useQuery({ queryKey: ['interaction', id], queryFn: () => api<Interaction>(`/interactions/${id}`), enabled: !!id })
}

export const createOrder = (data: Record<string, unknown>) =>
  api<Order>('/orders', { method: 'POST', json: data })

export const saveOrder = (id: string, data: Record<string, unknown>) =>
  api<Order>(`/orders/${id}`, { method: 'PATCH', json: data })

/** Orders the agent could not complete, waiting for the user. */
export function useOrderDrafts() {
  return useQuery({ queryKey: ['order-drafts'], queryFn: () => api<OrderDraft[]>('/order-drafts') })
}

export function useOrderDraft(id: string | null | undefined) {
  return useQuery({ queryKey: ['order-draft', id], queryFn: () => api<OrderDraft>(`/order-drafts/${id}`), enabled: !!id })
}

export const saveOrderDraft = (id: string, data: Record<string, unknown>) =>
  api<OrderDraft>(`/order-drafts/${id}`, { method: 'PATCH', json: data })

/** Mark the draft as complete (saving the data sent) and create the order. */
export const completeOrderDraft = (id: string, data: Record<string, unknown>) =>
  api<Order>(`/order-drafts/${id}/complete`, { method: 'POST', json: data })

export const discardOrderDraft = (id: string) => api<OrderDraft>(`/order-drafts/${id}/discard`, { method: 'POST' })


// ------------------------------------------------------------------ notes agent: tasks, facts, proposals

export interface TaskFilters { company_id?: string; order_id?: string; status?: string; due_until?: string }

/** Tasks (pending ones by default), overdue and dated first. */
export function useTasks(filters: TaskFilters = {}) {
  return useQuery({
    queryKey: ['tasks', filters],
    queryFn: () => api<Page<Task>>(`/tasks${qs({ ...filters, page_size: 100 })}`),
  })
}

export const createTask = (data: Record<string, unknown>) => api<Task>('/tasks', { method: 'POST', json: data })
export const updateTask = (id: string, data: Record<string, unknown>) => api<Task>(`/tasks/${id}`, { method: 'PATCH', json: data })
export const completeTask = (id: string) => api<Task>(`/tasks/${id}/done`, { method: 'POST' })
export const dismissTask = (id: string) => api<Task>(`/tasks/${id}/dismiss`, { method: 'POST' })

/** The "Lo que hay que saber" facts of a company and the topics used in the CRM. */
export function useCompanyFacts(companyId: string | undefined, includeArchived = false) {
  return useQuery({
    queryKey: ['facts', companyId, includeArchived],
    queryFn: () => api<CompanyFacts>(`/companies/${companyId}/facts${qs({ include_archived: includeArchived })}`),
    enabled: !!companyId,
  })
}

export const addFact = (companyId: string, data: { topic: string; text: string }) =>
  api<CompanyFact>(`/companies/${companyId}/facts`, { method: 'POST', json: data })
export const editFact = (id: string, data: { topic?: string; text?: string }) =>
  api<CompanyFact>(`/facts/${id}`, { method: 'PATCH', json: data })
export const archiveFact = (id: string) => api<CompanyFact>(`/facts/${id}/archive`, { method: 'POST' })
export const markFactsSeen = (companyId: string) => api<void>(`/companies/${companyId}/facts/seen`, { method: 'POST' })

/** Actions the notes agent proposed and that wait for the user. */
export function useProposals() {
  return useQuery({ queryKey: ['proposals'], queryFn: () => api<AgentProposal[]>('/note-agent/proposals') })
}

export const applyProposal = (id: string) => api<void>(`/note-agent/proposals/${id}/apply`, { method: 'POST' })
export const discardProposal = (id: string) => api<void>(`/note-agent/proposals/${id}/discard`, { method: 'POST' })

/** What the notes agent did with a note (loaded only when `enabled`). */
export function useNoteActions(interactionId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['note-actions', interactionId],
    queryFn: () => api<AgentAction[]>(`/note-agent/notes/${interactionId}/actions`),
    enabled,
  })
}

/** Answer the question the notes agent asked about a note (the next run picks it up). */
export const answerNoteQuestion = (interactionId: string, answer: string) =>
  api<unknown>(`/note-agent/notes/${interactionId}/answer`, { method: 'POST', json: { answer } })

/** Mark a company or contact created by the notes agent as checked. */
export const confirmReviewed = (kind: 'companies' | 'contacts', id: string) =>
  api<void>(`/${kind}/${id}/reviewed`, { method: 'POST' })


// ------------------------------------------------------------------ communication preferences

/** Families, frequencies and consent rule configured for the preferences (they rarely change). */
export function useCommunicationOptions() {
  return useQuery({
    queryKey: ['communication-options'],
    queryFn: () => api<CommunicationOptions>('/communication-options'),
    staleTime: Infinity,
  })
}

/** The communication preferences of a contact. */
export function useCommunicationPreferences(contactId: string | undefined) {
  return useQuery({
    queryKey: ['communication-preferences', contactId],
    queryFn: () => api<CommunicationPreference[]>(`/contacts/${contactId}/communication-preferences`),
    enabled: !!contactId,
  })
}

export const saveCommunicationPreference = (contactId: string, id: string | undefined, data: Record<string, unknown>) =>
  id
    ? api<CommunicationPreference>(`/communication-preferences/${id}`, { method: 'PATCH', json: data })
    : api<CommunicationPreference>(`/contacts/${contactId}/communication-preferences`, { method: 'POST', json: data })
