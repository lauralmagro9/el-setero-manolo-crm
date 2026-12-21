import { Download, FileText, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import DeleteButton from '@/components/DeleteButton'
import { Badge, Button, Card, EmptyState, ErrorMessage, Field, Input, Modal, PageHeader, Select, Spinner, Textarea } from '@/components/ui'
import { downloadDeliveryNotePdf, invoiceDeliveryNotes, useApiMutation, useDeliveryNotes } from '@/lib/hooks'
import type { DeliveryNote } from '@/lib/types'
import { formatDate, formatMoney, todayInput } from '@/lib/utils'

const PAGE_SIZE = 100

/** What a note carries, in one line: "2 kg Trufa negra, 1 kg Trufa blanca". */
const goods = (note: DeliveryNote) => note.items.map((i) => `${Number(i.quantity)} ${i.unit} ${i.description}`).join(', ')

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
function NoteRow({ note, checked, disabled, onToggle }: { note: DeliveryNote; checked: boolean; disabled: boolean; onToggle: () => void }) {
  const [error, setError] = useState<unknown>(null)
  const pending = note.invoice === null
  return (
    <Card className="flex flex-col gap-2">
      <div className="flex flex-wrap items-start gap-3">
        {pending && (
          <input type="checkbox" className="mt-1 size-5" checked={checked} disabled={disabled} onChange={onToggle}
            aria-label={`Seleccionar la hoja de entrega del ${formatDate(note.delivery_date)} de ${note.customer_name}`} />
        )}
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="font-semibold">
            <Link to={`/crm/empresas/${note.company_id}`} className="text-primary hover:underline">{note.customer_name}</Link>
            <span className="font-normal text-muted"> · {formatDate(note.delivery_date)}</span>
          </p>
          <p className="text-sm">{goods(note)}</p>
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
        <span className="flex-1" />
        <Button variant="outline" className="min-h-9" onClick={() => downloadDeliveryNotePdf(note).catch(setError)}><Download className="size-4" /> PDF</Button>
        {pending && (
          <DeleteButton iconOnly path={`/delivery-notes/${note.id}`} label="Borrar hoja de entrega"
            confirmText={`¿Borrar la hoja de entrega del ${formatDate(note.delivery_date)} de ${note.customer_name}?`} />
        )}
      </div>
      <ErrorMessage error={error} />
    </Card>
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
