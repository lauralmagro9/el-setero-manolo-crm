import { Download, Plus, Search, Truck, Wallet } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import ContactPicker from '@/components/ContactPicker'
import { FiscalChangedBadge, STATUS_TONE } from '@/components/InvoiceBadges'
import { Badge, Button, Card, EmptyState, ErrorMessage, Input, Modal, PageHeader, Select, Spinner, StatusSelect } from '@/components/ui'
import {
  downloadInvoicePdf, downloadTraceabilityPdf, resendInvoice, setInvoiceContact, setInvoiceEmailStatus, setInvoicePaid, useApiMutation, useInvoiceConfig,
  useInvoices,
} from '@/lib/hooks'
import { INVOICE_STATUS_LABELS, type EmailStatus, type Invoice, type InvoiceRef } from '@/lib/types'
import { formatDate, formatMoney, fullName } from '@/lib/utils'

const emailLabel: Record<EmailStatus, string> = { pending: 'Pendiente de envío', sent: 'Enviada', failed: 'Error de envío' }
const emailTone = { pending: 'yellow', sent: 'green', failed: 'red' } as const

/** Contact of a receipt to an individual, with the dialog to change it. */
function ReceiptContact({ invoice }: { invoice: Invoice }) {
  const [editing, setEditing] = useState(false)
  const [contactId, setContactId] = useState('')
  const save = useApiMutation(() => setInvoiceContact(invoice.id, contactId || null))
  const { contact } = invoice
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Button variant="ghost" className="min-h-9" onClick={() => { setContactId(contact?.id ?? ''); setEditing(true) }}>
        {contact ? 'Cambiar contacto' : 'Asociar contacto'}
      </Button>
      {editing && (
        <Modal title={`Contacto de ${invoice.invoice_number}`} onClose={() => setEditing(false)}>
          <div className="flex flex-col gap-4">
            <ContactPicker value={contactId} onChange={setContactId} />
            <ErrorMessage error={save.error} />
            <Button loading={save.isPending} onClick={() => save.mutate(undefined, { onSuccess: () => setEditing(false) })}>Guardar</Button>
          </div>
        </Modal>
      )}
    </div>
  )
}

/** "label NUMBER" for a related document, linking to its page. */
function Related({ label, doc }: { label: string; doc: InvoiceRef | null }) {
  return doc ? <Link to={`/crm/facturas/${doc.id}`} className="text-xs text-muted hover:underline">{label} {doc.invoice_number}</Link> : null
}

/**
 * One final invoice: a table row with `asRow`, otherwise a card. Collecting, converting, rectifying
 * and voiding are done from its own page (the number links to it).
 */
function Row({ invoice, asRow = false }: { invoice: Invoice; asRow?: boolean }) {
  const issued = invoice.status === 'emitida'
  const resend = useApiMutation(() => resendInvoice(invoice.id))
  const payment = useApiMutation((paid: boolean) => setInvoicePaid(invoice.id, paid))
  const marking = useApiMutation((sent: boolean) => setInvoiceEmailStatus(invoice.id, sent))
  const [error, setError] = useState<unknown>(null)
  // Stays disabled until the server confirms that emailing is enabled
  const emailEnabled = useInvoiceConfig().data?.email_enabled ?? false
  const date = invoice.issue_date && formatDate(invoice.issue_date)
  const linkStyle = 'text-primary underline-offset-2 hover:underline'
  const { company_id: companyId, contact } = invoice
  // The company or, on a receipt to an individual, its contact; plain text when there is neither
  const customer = companyId
    ? <Link to={`/crm/empresas/${companyId}`} className={linkStyle}>{invoice.customer_name}</Link>
    : contact
      ? <Link to={`/crm/contactos/${contact.id}`} className={linkStyle}>{fullName(contact.first_name, contact.last_name)}</Link>
      : <span>{invoice.customer_name ?? 'Particular'}</span>
  const receiptContact = invoice.buyer_type === 'particular' && <ReceiptContact invoice={invoice} />
  const kind = (
    <>
      <Badge>{invoice.invoice_type}</Badge>
      {Number(invoice.compensation_rate ?? 0) > 0 && <Badge>REAGP</Badge>}
      {invoice.traceability_number && <span className="text-xs text-muted">Trazabilidad {invoice.traceability_number}</span>}
      {invoice.status !== 'emitida' && <Badge tone={STATUS_TONE[invoice.status]}>{INVOICE_STATUS_LABELS[invoice.status]}</Badge>}
      {invoice.fiscal_data_changed && <FiscalChangedBadge />}
      <Related label="Convertido en" doc={invoice.converted_into} />
      <Related label={invoice.rectification_type === 'diferencias' ? 'Rectifica por diferencias a' : 'Rectifica a'} doc={invoice.rectified_invoice} />
      {invoice.differences.length > 0 && (
        <span className="text-xs text-muted">Rectificado por diferencias: {invoice.differences.map((d) => d.invoice_number).join(', ')}</span>
      )}
      <Related label="Sustituye a" doc={invoice.replaces} />
      <Related label="Rectificada por" doc={invoice.rectified_by} />
      {invoice.sources.length > 0 && (
        <span className="text-xs text-muted">Cubre {invoice.sources.map((d) => d.invoice_number).join(', ')}</span>
      )}
      {invoice.void_reason && <span className="text-xs text-danger">Motivo: {invoice.void_reason}</span>}
      {invoice.balance_status === 'vencida' && <Badge tone="red">Vencida</Badge>}
      {issued && invoice.due_date && !invoice.paid && (
        <span className="text-xs text-muted">Vence {formatDate(invoice.due_date)}</span>
      )}
    </>
  )
  const emailStatus = (
    <StatusSelect
      aria-label={`Estado del envío de ${invoice.invoice_number}`} tone={emailTone[invoice.email_status]}
      value={invoice.email_status} disabled={resend.isPending || marking.isPending}
      onChange={(e) => (e.target.value === 'send' ? resend.mutate(undefined) : marking.mutate(e.target.value === 'sent'))}
    >
      <option value="pending">{emailLabel.pending}</option>
      <option value="sent">{emailLabel.sent}</option>
      {invoice.email_status === 'failed' && <option value="failed" disabled>{emailLabel.failed}</option>}
      {/* The only choice that emails: the others just record the state */}
      {invoice.email_status !== 'sent' && (
        <option value="send" disabled={!emailEnabled}>{emailEnabled ? 'Enviar por correo ahora' : 'Enviar por correo (desactivado)'}</option>
      )}
    </StatusSelect>
  )
  // A rectification by differences is collected on the document it rectifies
  const paidStatus = invoice.rectification_type === 'diferencias' && invoice.rectified_invoice ? (
    <span className="text-xs text-muted">Se cobra en {(invoice.collected_on ?? invoice.rectified_invoice).invoice_number}</span>
  ) : (
    <StatusSelect
      aria-label={`Estado del pago de ${invoice.invoice_number}`} tone={invoice.paid ? 'green' : 'yellow'}
      value={invoice.paid ? 'paid' : 'unpaid'} disabled={payment.isPending || !issued}
      onChange={(e) => payment.mutate(e.target.value === 'paid')}
    >
      <option value="unpaid">
        {Number(invoice.paid_amount) > 0 ? `Pendiente ${formatMoney(invoice.outstanding_amount)}` : 'Pendiente de pago'}
      </option>
      <option value="paid">Pagada</option>
    </StatusSelect>
  )
  const actions = (
    <>
      <Button variant="outline" className="min-h-9" onClick={() => downloadInvoicePdf(invoice).catch(setError)}><Download className="size-4" /> PDF</Button>
      {invoice.traceability_number && (
        <Button variant="outline" className="min-h-9" onClick={() => downloadTraceabilityPdf(invoice).catch(setError)}><Download className="size-4" /> Trazabilidad</Button>
      )}
      <Link to={`/crm/facturas/${invoice.id}`}><Button variant="ghost" className="min-h-9">Ver</Button></Link>
    </>
  )
  const problems = (
    <>
      {invoice.email_error && <p className="text-xs text-danger">{invoice.email_error}</p>}
      <ErrorMessage error={resend.error ?? payment.error ?? marking.error ?? error} />
    </>
  )

  if (asRow) {
    return (
      <tr className="border-t border-border align-top">
        <td className="p-3 font-semibold"><Link to={`/crm/facturas/${invoice.id}`} className={linkStyle}>{invoice.invoice_number}</Link></td>
        <td className="p-3">{date}</td>
        <td className="p-3">{customer}{receiptContact}</td>
        <td className="p-3"><div className="flex flex-col items-start gap-1">{kind}</div></td>
        <td className="p-3">{emailStatus}</td>
        <td className="p-3">{paidStatus}</td>
        <td className="p-3">
          <div className="flex flex-wrap justify-end gap-2">{actions}</div>
          {problems}
        </td>
      </tr>
    )
  }

  return (
    <Card className="flex flex-col gap-2">
      <span className="font-semibold"><Link to={`/crm/facturas/${invoice.id}`} className={linkStyle}>{invoice.invoice_number}</Link></span>
      <p className="text-sm">{customer} <span className="text-muted">· {date}</span></p>
      {receiptContact}
      <div className="flex flex-wrap items-center gap-2">
        {kind}
        {emailStatus}
        {paidStatus}
        <span className="flex-1" />
        {actions}
      </div>
      {problems}
    </Card>
  )
}

export default function InvoicesPage() {
  const [filters, setFilters] = useState({ search: '', email_status: '', convertible: '', page: 1 })
  const { data, isLoading, error } = useInvoices(filters)
  const config = useInvoiceConfig()
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  return (
    <>
      <PageHeader title="Facturas" actions={(
        <div className="flex flex-wrap gap-2">
          <Link to="/crm/cobros"><Button variant="outline"><Wallet className="size-4" /> Cobros pendientes</Button></Link>
          {(config.data?.delivery_note_types.length ?? 0) > 0 && (
            <Link to="/crm/facturas/hojas-entrega"><Button variant="outline"><Truck className="size-4" /> Hojas de entrega</Button></Link>
          )}
          <Link to="/crm/facturas/nueva"><Button><Plus className="size-4" /> Nueva factura</Button></Link>
        </div>
      )} />
      <div className="mb-4 grid gap-2 sm:grid-cols-3">
        <div className="relative">
          <Search className="absolute top-3.5 left-3 size-4 text-muted" />
          <Input className="pl-9" placeholder="Buscar número o cliente…" value={filters.search}
            onChange={(e) => setFilters({ ...filters, search: e.target.value, page: 1 })} />
        </div>
        <Select aria-label="Estado del envío" value={filters.email_status} onChange={(e) => setFilters({ ...filters, email_status: e.target.value, page: 1 })}>
          <option value="">Cualquier estado de envío</option>
          <option value="pending">Pendiente de envío</option>
          <option value="sent">Enviada</option>
          <option value="failed">Error de envío</option>
        </Select>
        <Select aria-label="Documentos" value={filters.convertible} onChange={(e) => setFilters({ ...filters, convertible: e.target.value, page: 1 })}>
          <option value="">Todos los documentos</option>
          <option value="true">Trazabilidad sin Recibo REAGP</option>
        </Select>
      </div>
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data?.items.length === 0 ? <EmptyState>Todavía no hay facturas.</EmptyState> : (
        <>
          {/* Desktop: table */}
          <div className="hidden overflow-x-auto rounded-xl border border-border bg-card md:block">
            <table className="w-full text-left text-sm">
              <thead className="bg-primary-soft text-muted">
                <tr>
                  <th className="p-3">Número</th><th className="p-3">Fecha</th><th className="p-3">Cliente</th><th className="p-3">Tipo</th>
                  <th className="p-3">Envío</th><th className="p-3">Pago</th>
                  <th className="p-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody>{data?.items.map((i) => <Row key={i.id} invoice={i} asRow />)}</tbody>
            </table>
          </div>
          {/* Phone: cards */}
          <div className="flex flex-col gap-3 md:hidden">{data?.items.map((i) => <Row key={i.id} invoice={i} />)}</div>
        </>
      )}
      {data && data.total > data.page_size && (
        <div className="mt-4 flex items-center justify-end gap-2 text-sm">
          <Button variant="outline" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Anterior</Button>
          <span>{filters.page} / {pages}</span>
          <Button variant="outline" disabled={filters.page >= pages} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>Siguiente</Button>
        </div>
      )}
    </>
  )
}
