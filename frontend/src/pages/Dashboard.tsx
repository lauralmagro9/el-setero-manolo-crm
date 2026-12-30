import { FilePen, FileText, Plus, TriangleAlert, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import NewOrderForm from '@/components/NewOrderForm'
import OrderDrafts from '@/components/OrderDrafts'
import Pendings from '@/components/Pendings'
import Today, { AgentDoubts } from '@/components/Today'
import { Button, Card, ErrorMessage, Modal, PageHeader, Spinner } from '@/components/ui'
import { dismissFiscalAlert, useApiMutation, useDashboard, useFiscalAlerts, useSalesSummary } from '@/lib/hooks'
import type { Dashboard, FiscalChangeAlert, FiscalData, SalesPeriod } from '@/lib/types'
import { formatDate, todayInput } from '@/lib/utils'

const eur = (v: string) => new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR' }).format(Number(v))
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
/** "lun, 16 nov" from an ISO date. */
const shortDate = (iso: string) => new Intl.DateTimeFormat('es-ES', { weekday: 'short', day: 'numeric', month: 'short' })
  .format(new Date(`${iso}T00:00:00`))
/** "lunes, 16 de noviembre" from an ISO date. */
const longDate = (iso: string) => new Intl.DateTimeFormat('es-ES', { weekday: 'long', day: 'numeric', month: 'long' })
  .format(new Date(`${iso}T00:00:00`))
const missingNote = (n: number) => (n ? `${count(n, 'pedido', 'pedidos')} sin precio completo` : undefined)
const undocumentedNote = (n: number) => (n ? `${count(n, 'pedido entregado', 'pedidos entregados')} sin documento` : undefined)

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

/** Sales of a period: the documents that count (as declared), not the orders. */
function Sales({ title, period }: { title: string; period: SalesPeriod }) {
  return (
    <Figure
      title={title} value={eur(period.total)} to="/crm/analisis"
      detail={count(period.documents, 'documento', 'documentos')}
      note={[`Desde el ${shortDate(period.start)}`, undocumentedNote(period.undocumented_orders)].filter(Boolean).join(' · ')}
    />
  )
}

/** How many customers and leads are in each commercial status; each one opens the pipeline. */
function CustomersByStatus({ data }: { data: Dashboard }) {
  return (
    <Card className="flex flex-col gap-3">
      <h2 className="font-semibold">Clientes por estado</h2>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
        {data.customers_by_status.map(({ customer_status, count }) => (
          <li key={customer_status}>
            <Link to="/crm/pipeline" className="flex flex-col rounded-lg border border-border p-2 hover:bg-muted/10">
              <span className="text-xl font-bold text-primary">{count}</span>
              <span className="text-xs">{customer_status}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  )
}

/** The fiscal data that changed, old → new. */
function changes(alert: FiscalChangeAlert) {
  const fields: [keyof FiscalData, string][] = [['name', 'Nombre fiscal'], ['tax_id', 'NIF/CIF'], ['address', 'Dirección fiscal']]
  return fields.filter(([key]) => alert.printed[key] !== alert.current[key])
}

/** One document to rectify because its company changed its fiscal data: rectify it or keep it as it is. */
function FiscalAlert({ alert }: { alert: FiscalChangeAlert }) {
  const navigate = useNavigate()
  const dismiss = useApiMutation(() => dismissFiscalAlert(alert.invoice.id))
  return (
    <Card className="flex flex-col gap-2 border-accent text-sm">
      <p className="flex items-start gap-2">
        <TriangleAlert className="mt-0.5 size-4 shrink-0 text-accent-strong" />
        <span>
          Los datos fiscales de <Link className="font-semibold text-primary underline" to={`/crm/empresas/${alert.company_id}`}>{alert.company_name}</Link>{' '}
          han cambiado: la factura <b>{alert.invoice.invoice_number}</b>
          {alert.issue_date && <> del {formatDate(alert.issue_date)}</>} lleva los anteriores.
        </span>
      </p>
      <ul className="ml-6 list-disc text-muted">
        {changes(alert).map(([key, label]) => (
          <li key={key}>{label}: {alert.printed[key] || '—'} → <b>{alert.current[key] || '—'}</b></li>
        ))}
      </ul>
      <ErrorMessage error={dismiss.error} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => navigate(`/crm/facturas/${alert.invoice.id}`)}><FilePen className="size-4" /> Rectificar</Button>
        <Button variant="ghost" disabled={dismiss.isPending} onClick={() => dismiss.mutate(undefined)}>
          <X className="size-4" /> No rectificar esta factura
        </Button>
      </div>
    </Card>
  )
}

/** Alerts of the home screen: documents to rectify because the fiscal data of their company changed. */
function FiscalAlerts() {
  const { data } = useFiscalAlerts()
  if (!data || data.length === 0) return null
  return (
    <section className="mb-4 flex flex-col gap-3">
      <h2 className="font-semibold">Facturas con datos fiscales antiguos</h2>
      {data.map((alert) => <FiscalAlert key={alert.invoice.id} alert={alert} />)}
    </section>
  )
}

/** How sales are going: figures of the week and the month, and what is still to collect and to deliver. */
function Sums() {
  const { data, isLoading, error } = useSalesSummary()
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorMessage error={error} />
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Sales title="Esta semana" period={data.week} />
      <Sales title="Este mes" period={data.month} />
      <Figure
        title="Pendiente de cobro" to="/crm/cobros" value={eur(data.outstanding_total)}
        detail={data.outstanding_invoices ? count(data.outstanding_invoices, 'factura', 'facturas') : 'Nada pendiente'}
      />
      <Figure
        title="Pedidos por entregar" to="/crm/pedidos" value={String(data.undelivered_orders)}
        detail={data.undelivered_orders ? `Por valor de ${eur(data.undelivered_total)}` : 'Nada pendiente'}
        note={missingNote(data.undelivered_missing_price)}
      />
    </div>
  )
}

/** Home of the CRM: what needs attention today and, below, how sales are going. */
export default function DashboardPage() {
  const overview = useDashboard()
  const sales = useSalesSummary()
  const [ordering, setOrdering] = useState(false)

  return (
    <>
      <PageHeader title="Hoy" actions={
        <>
          <Button onClick={() => setOrdering(true)}><Plus className="size-4" /> Nuevo pedido</Button>
          <Link to="/crm/facturas/nueva"><Button variant="outline"><FileText className="size-4" /> Nueva factura</Button></Link>
        </>
      } />
      <p className="-mt-3 mb-4 text-sm text-muted first-letter:uppercase">{longDate(todayInput())}</p>
      <Today openOrders={sales.data?.undelivered_orders} />
      <AgentDoubts />
      <OrderDrafts />
      <Pendings />
      <FiscalAlerts />
      <h2 className="mt-6 mb-3 text-lg font-semibold">Cómo va el negocio</h2>
      <Sums />
      {overview.data && <div className="mt-3"><CustomersByStatus data={overview.data} /></div>}
      {ordering && <Modal title="Nuevo pedido" onClose={() => setOrdering(false)}><NewOrderForm onDone={() => setOrdering(false)} /></Modal>}
    </>
  )
}
