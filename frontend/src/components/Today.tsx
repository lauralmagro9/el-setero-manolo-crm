import { Check } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { saveOrder, useApiMutation, useInteractions, useOrders, useReceivables } from '@/lib/hooks'
import { ORDER_STATUSES, type Interaction, type Order } from '@/lib/types'
import { formatDate, formatMoney, fullName, todayInput, tomorrowInput } from '@/lib/utils'
import { CollectButton, DaysOverdue, Debtor, InvoiceNumber } from './Collect'
import { QuestionAnswer } from './NoteAgentInfo'
import { ORDER_TONE } from './orderTone'
import { Badge, Button, Card, ErrorMessage, Spinner } from './ui'

const OPEN_STATUSES = ORDER_STATUSES.filter((s) => s !== 'Entregado' && s !== 'Cancelado')
const OVERDUE_SHOWN = 5
const rowStyle = 'flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2 text-sm last:border-0 last:pb-0'

function Block({ title, link, children }: { title: string; link?: ReactNode; children: ReactNode }) {
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2"><h2 className="font-semibold">{title}</h2>{link}</div>
      {children}
    </Card>
  )
}

/** One order to deliver, with a shortcut to mark it as delivered. */
function Delivery({ order }: { order: Order }) {
  const deliver = useApiMutation(() => saveOrder(order.id, { status: 'Entregado' }))
  const contact = order.contact && fullName(order.contact.first_name, order.contact.last_name)
  const customer = order.company?.name ?? contact ?? 'Particular'
  return (
    <li className={rowStyle}>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2">
          <Link to={`/crm/pedidos/${order.id}`} className="font-semibold text-primary underline-offset-2 hover:underline">{customer}</Link>
          <Badge tone={ORDER_TONE[order.status]}>{order.status}</Badge>
        </p>
        <p className="text-muted">{order.items.map((i) => `${Number(i.quantity).toLocaleString('es-ES')} ${i.unit} ${i.product_name}`).join(', ')}</p>
        <ErrorMessage error={deliver.error} />
      </div>
      <Button variant="outline" className="min-h-9" aria-label={`Marcar como entregado: ${customer}`} loading={deliver.isPending} onClick={() => deliver.mutate(undefined)}>
        <Check className="size-4" /> Entregado
      </Button>
    </li>
  )
}

/** Orders not delivered yet whose date is tomorrow or earlier. `openOrders`: every order not delivered yet. */
function Deliveries({ openOrders }: { openOrders?: number }) {
  const today = todayInput()
  const tomorrow = tomorrowInput()
  const filters = { statuses: OPEN_STATUSES, delivery_to: tomorrow }
  const { data, isLoading, error } = useOrders({ ...filters, page_size: 100 })
  const byDate = [...data?.items ?? []].sort((a, b) => (a.requested_delivery_date ?? '').localeCompare(b.requested_delivery_date ?? ''))
  const day = (o: Order) => o.requested_delivery_date ?? ''
  const groups = [
    { label: 'Atrasadas', orders: byDate.filter((o) => day(o) < today), late: true },
    { label: 'Hoy', orders: byDate.filter((o) => day(o) === today) },
    { label: 'Mañana', orders: byDate.filter((o) => day(o) === tomorrow) },
  ]
  const others = data && openOrders !== undefined ? openOrders - data.total : 0
  return (
    <Block title="Entregas" link={!!data?.total && <Link to="/crm/pedidos" state={{ filters }} className="text-sm text-primary underline">Ver en Pedidos</Link>}>
      <ErrorMessage error={error} />
      {isLoading && <Spinner />}
      {data?.total === 0 && <p className="text-sm text-muted">Nada que entregar hoy ni mañana.</p>}
      {groups.filter((g) => g.orders.length > 0).map((g) => (
        <div key={g.label}>
          <h3 className={`mb-2 text-xs font-semibold uppercase ${g.late ? 'text-danger' : 'text-muted'}`}>{g.label}</h3>
          <ul className="flex flex-col gap-2">
            {g.orders.map((o) => <Delivery key={o.id} order={o} />)}
          </ul>
        </div>
      ))}
      {others > 0 && (
        <p className="text-sm text-muted">
          {others === 1 ? 'Hay 1 pedido más' : `Hay ${others} pedidos más`} para otro día o sin fecha.{' '}
          <Link to="/crm/pedidos" state={{ filters: { statuses: OPEN_STATUSES } }} className="text-primary underline">Ver todos</Link>
        </p>
      )}
    </Block>
  )
}

/** The documents whose payment is most overdue. */
function Overdue() {
  const { data, isLoading, error } = useReceivables()
  const overdue = data?.invoices.filter((r) => r.days_overdue > 0) ?? []
  return (
    <Block title="Cobros vencidos" link={<Link to="/crm/cobros" className="text-sm text-primary underline">Ver todos los cobros</Link>}>
      <ErrorMessage error={error} />
      {isLoading && <Spinner />}
      {data && overdue.length === 0 && <p className="text-sm text-muted">Ningún cobro vencido.</p>}
      {overdue.length > 0 && (
        <>
          <p className="text-sm"><b className="text-danger">{formatMoney(data!.overdue_total)}</b> en {overdue.length} {overdue.length === 1 ? 'factura' : 'facturas'}</p>
          <ul className="flex flex-col gap-2">
            {overdue.slice(0, OVERDUE_SHOWN).map((r) => (
              <li key={r.id} className={rowStyle}>
                <div className="min-w-0 flex-1">
                  <p><Debtor row={r} /> · <b>{formatMoney(r.outstanding)}</b></p>
                  <p className="flex flex-wrap items-center gap-2 text-muted"><InvoiceNumber row={r} /> <DaysOverdue days={r.days_overdue} /></p>
                </div>
                <CollectButton row={r} />
              </li>
            ))}
          </ul>
          {overdue.length > OVERDUE_SHOWN && <p className="text-sm text-muted">Se muestran los {OVERDUE_SHOWN} más atrasados.</p>}
        </>
      )}
    </Block>
  )
}

/** A note the agent asked about, with the box to answer. */
function Doubt({ note }: { note: Interaction }) {
  if (!note.agent_question) return null
  return (
    <li className="flex flex-col gap-1 text-sm">
      <p className="text-muted">
        <Link to={`/crm/interacciones/${note.id}`} className="text-primary underline">Nota del {formatDate(note.occurred_at)}</Link>
        {note.company && ` · ${note.company.name}`}
      </p>
      <QuestionAnswer interactionId={note.id} question={note.agent_question} />
    </li>
  )
}

/** What the notes agent is waiting for an answer to. Hidden when there is nothing. */
export function AgentDoubts() {
  const { data } = useInteractions({ processing_status: 'requiere_respuesta', page_size: 100 })
  // The answered ones keep this state until the agent runs again
  const waiting = data?.items.filter((n) => n.agent_question && !n.agent_answer) ?? []
  if (waiting.length === 0) return null
  return (
    <div className="mb-4">
      <Block title="Dudas del agente"><ul className="flex flex-col gap-3">{waiting.map((n) => <Doubt key={n.id} note={n} />)}</ul></Block>
    </div>
  )
}

/** What has to be delivered and collected today. */
export default function Today({ openOrders }: { openOrders?: number }) {
  return (
    <div className="mb-4 grid items-start gap-4 lg:grid-cols-2">
      <Deliveries openOrders={openOrders} />
      <Overdue />
    </div>
  )
}
