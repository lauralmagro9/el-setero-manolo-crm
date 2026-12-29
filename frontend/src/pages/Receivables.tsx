import { Wallet } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PaymentsDialog } from '@/components/InvoiceDialogs'
import { Badge, Button, Card, EmptyState, ErrorMessage, Modal, PageHeader, Spinner } from '@/components/ui'
import { useInvoice, useReceivables } from '@/lib/hooks'
import type { Receivable } from '@/lib/types'
import { formatDate, formatMoney, fullName } from '@/lib/utils'

const linkStyle = 'text-primary underline-offset-2 hover:underline'

/** Record a payment of a document of the list, which does not carry its payments. */
function CollectDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error } = useInvoice(id)
  if (data) return <PaymentsDialog invoice={data} onClose={onClose} />
  return <Modal title="Cobro" onClose={onClose}>{error ? <ErrorMessage error={error} /> : <Spinner />}</Modal>
}

/** Who owes it, with a link to their page. */
function Customer({ row }: { row: Receivable }) {
  if (row.company_id) return <Link to={`/crm/empresas/${row.company_id}`} className={linkStyle}>{row.customer_name}</Link>
  if (row.contact) return <Link to={`/crm/contactos/${row.contact.id}`} className={linkStyle}>{fullName(row.contact.first_name, row.contact.last_name)}</Link>
  return <>{row.customer_name ?? 'Particular'}</>
}

/** What customers still owe: totals by days overdue and the documents, the most overdue first. */
export default function ReceivablesPage() {
  const { data, isLoading, error } = useReceivables()
  const [collecting, setCollecting] = useState<string | null>(null)
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorMessage error={error} />

  const number = (r: Receivable) => <Link to={`/crm/facturas/${r.id}`} className={`font-semibold ${linkStyle}`}>{r.invoice_number}</Link>
  const collect = (r: Receivable) => (
    <Button variant="outline" className="min-h-9" aria-label={`Cobrar ${r.invoice_number}`} onClick={() => setCollecting(r.id)}><Wallet className="size-4" /> Cobrar</Button>
  )
  const due = (r: Receivable) => <>{r.due_date && formatDate(r.due_date)} {r.days_overdue > 0 && <Badge tone="red">{r.days_overdue} {r.days_overdue === 1 ? 'día' : 'días'}</Badge>}</>

  return (
    <>
      <Link to="/crm/facturas" className="mb-3 inline-block text-sm text-muted hover:underline">← Facturas</Link>
      <PageHeader title="Cobros pendientes" />
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {data.buckets.map((b, i) => (
          <Card key={b.label} className="flex flex-col gap-1">
            <h2 className="text-sm font-semibold">{b.label}</h2>
            <p className={i === 0 ? 'text-2xl font-bold text-primary' : 'text-2xl font-bold text-danger'}>{formatMoney(b.total)}</p>
            <p className="text-xs text-muted">{b.count} {b.count === 1 ? 'documento' : 'documentos'}</p>
          </Card>
        ))}
      </div>
      <p className="mb-3 text-sm">
        Total pendiente: <b>{formatMoney(data.total)}</b>, de los que <b>{formatMoney(data.overdue_total)}</b> ya han vencido.
      </p>
      {data.invoices.length === 0 ? <EmptyState>No hay nada pendiente de cobro.</EmptyState> : (
        <>
        {/* Phone: cards */}
        <div className="flex flex-col gap-3 md:hidden">
          {data.invoices.map((r) => (
            <Card key={r.id} className="flex flex-col gap-2 text-sm">
              <div className="flex items-center justify-between gap-2">{number(r)}<b>{formatMoney(r.outstanding)}</b></div>
              <p><Customer row={r} /></p>
              <div className="flex items-center justify-between gap-2"><span className="text-muted">Vence {due(r)}</span>{collect(r)}</div>
            </Card>
          ))}
        </div>
        {/* Desktop: table */}
        <div className="hidden overflow-x-auto rounded-xl border border-border bg-card md:block">
          <table className="w-full text-left text-sm">
            <thead className="bg-primary-soft text-muted">
              <tr>
                <th className="p-3">Documento</th><th className="p-3">Cliente</th><th className="p-3">Emitido</th>
                <th className="p-3">Vence</th><th className="p-3 text-right">Pendiente</th>
                <th className="p-3"><span className="sr-only">Acciones</span></th>
              </tr>
            </thead>
            <tbody>
              {data.invoices.map((r) => (
                <tr key={r.id} className="border-t border-border">
                  <td className="p-3">{number(r)}</td>
                  <td className="p-3"><Customer row={r} /></td>
                  <td className="p-3">{r.issue_date && formatDate(r.issue_date)}</td>
                  <td className="p-3">{due(r)}</td>
                  <td className="p-3 text-right font-semibold">{formatMoney(r.outstanding)}</td>
                  <td className="p-3 text-right">{collect(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        </>
      )}
      {collecting && <CollectDialog id={collecting} onClose={() => setCollecting(null)} />}
    </>
  )
}
