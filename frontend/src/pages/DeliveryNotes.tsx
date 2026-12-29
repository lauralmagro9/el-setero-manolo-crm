import { ArrowLeft, Download, FileText, Link2, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import DeleteButton from '@/components/DeleteButton'
import { Badge, Button, Card, EmptyState, ErrorMessage, Field, Input, Modal, PageHeader, Select, Spinner, Textarea } from '@/components/ui'
import { downloadDeliveryNotePdf, invoiceDeliveryNotes, linkDeliveryNoteOrder, useApiMutation, useDeliveryNote, useDeliveryNotes, useOrders } from '@/lib/hooks'
import type { DeliveryNote } from '@/lib/types'
import { formatDate, formatDateTime, formatMoney, productLabel, todayInput } from '@/lib/utils'

const PAGE_SIZE = 100

/** Orders of the company offered to be linked to a note (the newest ones). */
const ORDERS_OFFERED = 100

/** The lines of a note: quantity, product, species and description (unless it only repeats the name). */
function Goods({ note }: { note: DeliveryNote }) {
  return (
    <ul className="text-sm">
      {note.items.map((i) => (
        <li key={i.id}>
          {Number(i.quantity)} {i.unit} · {i.product_name ?? i.description}
          {i.species && <> · <i>{i.species}</i></>}
          {i.product_name && i.description !== i.product_name && ` · ${i.description}`}
        </li>
      ))}
    </ul>
  )
}

/** Choose the order that a note made without one delivers. */
function LinkOrderDialog({ note, onClose }: { note: DeliveryNote; onClose: () => void }) {
  const { data, isLoading, error } = useOrders({ company_id: note.company_id, page_size: ORDERS_OFFERED })
  const link = useApiMutation((orderId: string) => linkDeliveryNoteOrder(note.id, orderId))
  const products = new Set(note.items.map((i) => i.product_id))
  const orders = data?.items.filter((o) => o.status !== 'Cancelado' && !o.delivery_note && o.invoices.length === 0
    && o.items.some((i) => products.has(i.product_id)))
  return (
    <Modal title="Ligar a un pedido" onClose={onClose}>
      <div className="flex flex-col gap-3 text-sm">
        <p>¿Qué pedido de <b>{note.customer_name}</b> entrega la hoja del {formatDate(note.delivery_date)}?</p>
        {isLoading && <Spinner />}
        {orders?.length === 0 && <EmptyState>No hay pedidos de esta empresa con estos productos y sin factura ni hoja de entrega.</EmptyState>}
        {orders?.map((o) => (
          <button key={o.id} type="button" disabled={link.isPending} onClick={() => link.mutate(o.id, { onSuccess: onClose })}
            className="rounded-lg border border-border p-3 text-left hover:bg-primary-soft">
            <span className="font-semibold">Pedido del {formatDateTime(o.requested_at)}</span>
            {o.items.map((i) => (
              <span key={i.id} className="block text-muted">
                {Number(i.quantity)} {i.unit} · {productLabel({ name: i.product_name, species: i.product_species, description: i.product_description })}
                {i.agreed_unit_price_after_tax && ` · ${formatMoney(i.agreed_unit_price_after_tax)}/${i.unit}`}
              </span>
            ))}
          </button>
        ))}
        <ErrorMessage error={error ?? link.error} />
        {link.error && <p className="text-muted">Si el precio de la hoja no es el acordado, bórrala y créala de nuevo desde el pedido.</p>}
      </div>
    </Modal>
  )
}

/** Issue date and notes of the invoice that groups the selected delivery notes. */
function InvoiceDialog({ notes, onClose }: { notes: DeliveryNote[]; onClose: () => void }) {
  const navigate = useNavigate()
  const [issueDate, setIssueDate] = useState(todayInput())
  const [extra, setExtra] = useState('')
  const issue = useApiMutation(() => invoiceDeliveryNotes({
    delivery_note_ids: notes.map((n) => n.id), issue_date: issueDate || null, notes: extra || null,
  }))
  const total = notes.reduce((sum, n) => sum + Number(n.total), 0)
  return (
    <Modal title="Generar factura" onClose={onClose}>
      <div className="flex flex-col gap-4 text-sm">
        <p>
          Factura a <b>{notes[0].customer_name}</b> con {notes.length === 1 ? 'la hoja de entrega' : `las ${notes.length} hojas de entrega`} del{' '}
          {notes.map((n) => formatDate(n.delivery_date)).join(', ')}.
        </p>
        <p>Total sin IVA: <b>{formatMoney(total)}</b>. La factura añade el IVA y toma el siguiente número de la serie L.</p>
        <Field label="Fecha de expedición *"><Input type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} /></Field>
        <Field label="Notas (aparecen en la factura)"><Textarea value={extra} onChange={(e) => setExtra(e.target.value)} /></Field>
        <ErrorMessage error={issue.error} />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancelar</Button>
          <Button loading={issue.isPending} disabled={!issueDate}
            onClick={() => issue.mutate(undefined, { onSuccess: (invoice) => navigate(`/crm/facturas/${invoice.id}`) })}>
            Confirmar y generar
          </Button>
        </div>
      </div>
    </Modal>
  )
}

/** One delivery note: checkbox (pending ones), date, customer, goods, total, state and actions. */
function NoteRow({ note, checked, disabled, onToggle, onDeleted }: {
  note: DeliveryNote; checked?: boolean; disabled?: boolean
  /** Without it there is no checkbox. */
  onToggle?: () => void
  onDeleted?: () => void
}) {
  const [error, setError] = useState<unknown>(null)
  const [linking, setLinking] = useState(false)
  const pending = note.invoice === null
  return (
    <Card className="flex flex-col gap-2">
      <div className="flex flex-wrap items-start gap-3">
        {pending && onToggle && (
          <input type="checkbox" className="mt-1 size-5" checked={checked} disabled={disabled} onChange={onToggle}
            aria-label={`Seleccionar la hoja de entrega del ${formatDate(note.delivery_date)} de ${note.customer_name}`} />
        )}
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="font-semibold">
            <Link to={`/crm/empresas/${note.company_id}`} className="text-primary hover:underline">{note.customer_name}</Link>
            <span className="font-normal text-muted"> · {formatDate(note.delivery_date)}</span>
          </p>
          <Goods note={note} />
          {note.notes && <p className="text-xs whitespace-pre-wrap text-muted">{note.notes}</p>}
        </div>
        <div className="flex flex-col items-end gap-1">
          <b>{formatMoney(note.total)}</b>
          <span className="text-xs text-muted">sin IVA</span>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {pending
          ? <Badge tone="yellow">Pendiente de facturar</Badge>
          : <Link to={`/crm/facturas/${note.invoice!.id}`}><Badge tone="green">Facturada en {note.invoice!.invoice_number}</Badge></Link>}
        {note.order && <Link to={`/crm/pedidos/${note.order.id}`}><Badge>Pedido del {formatDate(note.order.requested_at.slice(0, 10))}</Badge></Link>}
        <span className="flex-1" />
        {pending && !note.order && (
          <Button variant="outline" className="min-h-9" onClick={() => setLinking(true)}><Link2 className="size-4" /> Ligar a un pedido</Button>
        )}
        <Button variant="outline" className="min-h-9" onClick={() => downloadDeliveryNotePdf(note).catch(setError)}><Download className="size-4" /> PDF</Button>
        {pending && (
          <DeleteButton iconOnly onDone={onDeleted} path={`/delivery-notes/${note.id}`} label="Borrar hoja de entrega"
            confirmText={`¿Borrar la hoja de entrega del ${formatDate(note.delivery_date)} de ${note.customer_name}?`} />
        )}
      </div>
      <ErrorMessage error={error} />
      {linking && <LinkOrderDialog note={note} onClose={() => setLinking(false)} />}
    </Card>
  )
}

/** One delivery note: where its order leads. */
export function DeliveryNotePage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: note, isLoading, error } = useDeliveryNote(id)
  const [invoicing, setInvoicing] = useState(false)
  return (
    <>
      <Link to="/crm/facturas/hojas-entrega" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:underline"><ArrowLeft className="size-4" /> Hojas de entrega</Link>
      <PageHeader title="Hoja de entrega" actions={note && !error && note.invoice === null && (
        <Button onClick={() => setInvoicing(true)}><FileText className="size-4" /> Generar factura</Button>
      )} />
      <ErrorMessage error={error} />
      {isLoading && <Spinner />}
      {note && !error && <NoteRow note={note} onDeleted={() => navigate('/crm/facturas/hojas-entrega', { replace: true })} />}
      {note && invoicing && <InvoiceDialog notes={[note]} onClose={() => setInvoicing(false)} />}
    </>
  )
}

export default function DeliveryNotesPage() {
  const [filters, setFilters] = useState({ pending: 'true', page: 1 })
  const { data, isLoading, error } = useDeliveryNotes({ ...filters, page_size: PAGE_SIZE })
  const [selected, setSelected] = useState<string[]>([])
  const [invoicing, setInvoicing] = useState(false)
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  const chosen = (data?.items ?? []).filter((n) => selected.includes(n.id) && n.invoice === null)
  // Only notes of one company go into an invoice: once one is chosen, the others' boxes are disabled
  const company = chosen[0]?.company_id
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]))

  return (
    <>
      <PageHeader title="Hojas de entrega" actions={(
        <div className="flex flex-wrap gap-2">
          <Link to="/crm/facturas"><Button variant="ghost">Volver a facturas</Button></Link>
          <Link to="/crm/facturas/nueva"><Button variant="outline"><Plus className="size-4" /> Nuevo documento</Button></Link>
        </div>
      )} />
      <p className="mb-4 text-sm text-muted">
        Las hojas de entrega no tienen número ni IVA y no cuentan como venta. Marca las pendientes de una empresa y genera su factura.
      </p>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select aria-label="Estado" className="max-w-xs" value={filters.pending}
          onChange={(e) => { setSelected([]); setFilters({ pending: e.target.value, page: 1 }) }}>
          <option value="true">Pendientes de facturar</option>
          <option value="false">Facturadas</option>
          <option value="">Todas</option>
        </Select>
        <span className="flex-1" />
        {chosen.length > 0 && (
          <Button onClick={() => setInvoicing(true)}><FileText className="size-4" /> Generar factura ({chosen.length})</Button>
        )}
      </div>
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data?.items.length === 0 ? <EmptyState>No hay hojas de entrega.</EmptyState> : (
        <div className="flex flex-col gap-3">
          {data?.items.map((note) => (
            <NoteRow key={note.id} note={note} checked={selected.includes(note.id)}
              disabled={!!company && note.company_id !== company} onToggle={() => toggle(note.id)} />
          ))}
        </div>
      )}
      {data && data.total > data.page_size && (
        <div className="mt-4 flex items-center justify-end gap-2 text-sm">
          <Button variant="outline" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Anterior</Button>
          <span>{filters.page} / {pages}</span>
          <Button variant="outline" disabled={filters.page >= pages} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>Siguiente</Button>
        </div>
      )}
      {invoicing && chosen.length > 0 && <InvoiceDialog notes={chosen} onClose={() => setInvoicing(false)} />}
    </>
  )
}
