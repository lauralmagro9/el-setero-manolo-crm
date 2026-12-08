import { Link } from 'react-router-dom'
import { Badge, Card, EmptyState, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { useReceivables } from '@/lib/hooks'
import { formatDate, formatMoney } from '@/lib/utils'

/** What customers still owe: totals by days overdue and the documents, the most overdue first. */
export default function ReceivablesPage() {
  const { data, isLoading, error } = useReceivables()
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorMessage error={error} />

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
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-left text-sm">
            <thead className="bg-primary-soft text-muted">
              <tr>
                <th className="p-3">Documento</th><th className="p-3">Cliente</th><th className="p-3">Emitido</th>
                <th className="p-3">Vence</th><th className="p-3 text-right">Pendiente</th>
              </tr>
            </thead>
            <tbody>
              {data.invoices.map((r) => (
                <tr key={r.id} className="border-t border-border">
                  <td className="p-3 font-semibold">{r.invoice_number}</td>
                  <td className="p-3">
                    {r.company_id
                      ? <Link to={`/crm/empresas/${r.company_id}`} className="text-primary hover:underline">{r.customer_name}</Link>
                      : r.customer_name ?? 'Particular'}
                  </td>
                  <td className="p-3">{r.issue_date && formatDate(r.issue_date)}</td>
                  <td className="p-3">
                    {r.due_date && formatDate(r.due_date)}{' '}
                    {r.days_overdue > 0 && <Badge tone="red">{r.days_overdue} días</Badge>}
                  </td>
                  <td className="p-3 text-right font-semibold">{formatMoney(r.outstanding)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
