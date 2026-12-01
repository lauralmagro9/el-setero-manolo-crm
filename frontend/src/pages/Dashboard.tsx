import { Link } from 'react-router-dom'
import { Card, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { useSalesSummary } from '@/lib/hooks'
import type { SalesPeriod } from '@/lib/types'

const eur = (v: string) => new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR' }).format(Number(v))
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
/** "lun, 16 nov" from an ISO date. */
const shortDate = (iso: string) => new Intl.DateTimeFormat('es-ES', { weekday: 'short', day: 'numeric', month: 'short' })
  .format(new Date(`${iso}T00:00:00`))
const missingNote = (n: number) => (n ? `${count(n, 'pedido', 'pedidos')} sin precio completo` : undefined)

/** One figure of the overview; with `to` the whole card is a link. */
function Figure({ title, value, detail, note, to }: {
  title: string; value: string; detail: string; note?: string; to?: string
}) {
  const body = (
    <Card className="flex h-full flex-col gap-1">
      <h2 className="font-semibold">{title}</h2>
      <p className="text-2xl font-bold break-words text-primary sm:text-3xl">{value}</p>
      <p className="text-sm">{detail}</p>
      {note && <p className="text-xs text-muted">{note}</p>}
    </Card>
  )
  return to ? <Link to={to}>{body}</Link> : body
}

/** Delivered sales of a period. */
function Sales({ title, period }: { title: string; period: SalesPeriod }) {
  return (
    <Figure
      title={title} value={eur(period.total)}
      detail={count(period.orders, 'pedido entregado', 'pedidos entregados')}
      note={[`Desde el ${shortDate(period.start)}`, missingNote(period.orders_missing_price)].filter(Boolean).join(' · ')}
    />
  )
}

/** Home of the CRM: how sales are going. */
export default function DashboardPage() {
  const { data, isLoading, error } = useSalesSummary()
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorMessage error={error} />

  return (
    <>
      <PageHeader title="Inicio" />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Sales title="Esta semana" period={data.week} />
        <Sales title="Este mes" period={data.month} />
        <Figure
          title="Pendiente de cobro" to="/crm/facturas" value={eur(data.outstanding_total)}
          detail={data.outstanding_invoices ? count(data.outstanding_invoices, 'factura', 'facturas') : 'Nada pendiente'}
        />
        <Figure
          title="Pedidos por entregar" to="/crm/pedidos" value={String(data.undelivered_orders)}
          detail={data.undelivered_orders ? `Por valor de ${eur(data.undelivered_total)}` : 'Nada pendiente'}
          note={missingNote(data.undelivered_missing_price)}
        />
      </div>
    </>
  )
}
