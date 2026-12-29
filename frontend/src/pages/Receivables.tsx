import { Link } from 'react-router-dom'
import { CollectButton, DaysOverdue, Debtor, InvoiceNumber } from '@/components/Collect'
import { Card, EmptyState, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { useReceivables } from '@/lib/hooks'
import type { Receivable } from '@/lib/types'
import { formatDate, formatMoney } from '@/lib/utils'

/** What customers still owe: totals by days overdue and the documents, the most overdue first. */
export default function ReceivablesPage() {
  const { data, isLoading, error } = useReceivables()
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorMessage error={error} />

  const due = (r: Receivable) => <>{r.due_date && formatDate(r.due_date)} <DaysOverdue days={r.days_overdue} /></>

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
              <div className="flex items-center justify-between gap-2"><InvoiceNumber row={r} /><b>{formatMoney(r.outstanding)}</b></div>
              <p><Debtor row={r} /></p>
              <div className="flex items-center justify-between gap-2"><span className="text-muted">Vence {due(r)}</span><CollectButton row={r} /></div>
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
                  <td className="p-3"><InvoiceNumber row={r} /></td>
                  <td className="p-3"><Debtor row={r} /></td>
                  <td className="p-3">{r.issue_date && formatDate(r.issue_date)}</td>
                  <td className="p-3">{due(r)}</td>
                  <td className="p-3 text-right font-semibold">{formatMoney(r.outstanding)}</td>
                  <td className="p-3 text-right"><CollectButton row={r} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        </>
      )}
    </>
  )
}
