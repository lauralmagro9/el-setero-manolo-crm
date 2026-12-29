import { Bot, FileText, Pencil, Repeat } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { saveOrder, useApiMutation } from '@/lib/hooks'
import { ORDER_STATUSES, type Order, type OrderStatus } from '@/lib/types'
import { formatDate, formatDateTime, fullName, productLabel } from '@/lib/utils'
import DeleteButton from './DeleteButton'
import { ORDER_TONE } from './orderTone'
import OrderLinkForm from './OrderLinkForm'
import RepeatOrderForm from './RepeatOrderForm'
import { Badge, Button, Card, ErrorMessage, Modal, StatusSelect } from './ui'

const eur = (v: string | number) => new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR', maximumFractionDigits: 4 }).format(Number(v))

/**
 * One order with its lines, invoices (and whether they are paid) and the edit dialog.
 * With `asRow` it is a table row (columns: see the orders page); otherwise a card.
 */
export default function OrderCard({ order, showCompany = true, asRow = false, onDeleted }: {
  order: Order; showCompany?: boolean; asRow?: boolean; onDeleted?: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [repeating, setRepeating] = useState(false)
  const changeStatus = useApiMutation((next: OrderStatus) => saveOrder(order.id, { status: next }))
  const company = order.company ? (
    <Link to={`/crm/empresas/${order.company.id}`} className="font-semibold text-primary underline-offset-2 hover:underline">
      {order.company.name}
    </Link>
  ) : <span className="font-semibold">Particular</span>
  const contact = order.contact && (
    <Link to={`/crm/contactos/${order.contact.id}`} className="text-muted underline-offset-2 hover:underline">
      {fullName(order.contact.first_name, order.contact.last_name)}
    </Link>
  )
  const status = (
    <>
      <StatusSelect
        aria-label="Estado del pedido" tone={ORDER_TONE[order.status]} value={order.status} disabled={changeStatus.isPending}
        onChange={(e) => changeStatus.mutate(e.target.value as OrderStatus)}
      >
        {ORDER_STATUSES.map((s) => <option key={s}>{s}</option>)}
      </StatusSelect>
      {order.created_by_agent && <Bot className="size-4 text-primary" aria-label="Creado por el agente" />}
    </>
  )
  const items = (
    <ul className="text-sm">
      {order.items.map((i) => (
        <li key={i.id}>
          {Number(i.quantity)} {i.unit} · {productLabel({ name: i.product_name, species: i.product_species, description: i.product_description })} ·{' '}
          {i.agreed_unit_price_after_tax
            ? <b>{eur(i.agreed_unit_price_after_tax)}/{i.unit}</b>
            : <span className="text-muted">sin precio acordado</span>}
        </li>
      ))}
    </ul>
  )
  // Only the lines with an agreed price add up; with some missing the total is marked as partial
  const priced = order.items.filter((i) => i.agreed_unit_price_after_tax)
  const total = priced.length > 0 ? (
    <>
      <b>{eur(priced.reduce((sum, i) => sum + Math.round(Number(i.quantity) * Number(i.agreed_unit_price_after_tax) * 100) / 100, 0))}</b>
      {priced.length < order.items.length && <span className="block text-xs text-muted">Parcial: faltan precios</span>}
    </>
  ) : <span className="text-muted">Sin precio</span>
  const invoices = (order.invoices.length > 0 || order.delivery_note) && (
    <div className="flex flex-wrap gap-2">
      {order.delivery_note && (
        <Link to={`/crm/facturas/hojas-entrega/${order.delivery_note.id}`}>
          <Badge tone={order.invoices.length > 0 ? 'neutral' : 'yellow'}>
            Hoja de entrega {formatDate(order.delivery_note.delivery_date)}{order.invoices.length === 0 && ' · Sin facturar'}
          </Badge>
        </Link>
      )}
      {order.invoices.map((i) => (
        <Link key={i.id} to={`/crm/facturas/${i.id}`}>
          <Badge tone={i.paid ? 'green' : 'yellow'}>{i.invoice_number} · {i.paid ? 'Pagada' : 'Pendiente de pago'}</Badge>
        </Link>
      ))}
    </div>
  )
  const voiceNote = order.source_interaction_id && (
    <Link to={`/crm/interacciones/${order.source_interaction_id}`} className="text-sm text-primary underline">Ver nota de voz</Link>
  )
  // An order is invoiced (or delivered with a delivery note) once, from the invoice form already filled with it
  const invoiceButton = order.invoices.length === 0 && !order.delivery_note && order.status !== 'Cancelado' && (
    <Link to="/crm/facturas/nueva" state={{ order }}>
      <Button variant="outline" className="min-h-9 whitespace-nowrap"><FileText className="size-4" /> Crear factura</Button>
    </Link>
  )
  const editButton = <Button variant="outline" className="min-h-9" onClick={() => setEditing(true)}><Pencil className="size-4" /> Editar</Button>
  const repeatButton = <Button variant="outline" className="min-h-9" onClick={() => setRepeating(true)}><Repeat className="size-4" /> Repetir</Button>
  const deleteButton = (
    <DeleteButton iconOnly onDone={onDeleted} path={`/orders/${order.id}`} label="Borrar pedido"
      confirmText={`¿Borrar el pedido de ${order.company?.name ?? (order.contact ? fullName(order.contact.first_name, order.contact.last_name) : 'un particular')} del ${formatDateTime(order.requested_at)}? También se borrarán sus tareas y avisos.`} />
  )
  const dialog = repeating ? (
    <Modal title="Repetir pedido" onClose={() => setRepeating(false)}>
      <RepeatOrderForm order={order} onDone={() => setRepeating(false)} />
    </Modal>
  ) : editing && (
    <Modal title="Editar pedido" onClose={() => setEditing(false)}>
      <OrderLinkForm
        interactionId={order.source_interaction_id} companyId={order.company_id}
        contactId={order.contact_id} order={order} onDone={() => setEditing(false)}
      />
    </Modal>
  )

  if (asRow) {
    return (
      <tr className="border-t border-border align-top">
        <td className="p-3"><div className="flex flex-col">{showCompany && company}{contact}</div></td>
        <td className="p-3"><div className="flex items-center gap-2">{status}</div><ErrorMessage error={changeStatus.error} /></td>
        <td className="p-3">
          {items}
          {order.notes && <p className="mt-1 text-muted">{order.notes}</p>}
          {voiceNote}
        </td>
        <td className="p-3 text-right whitespace-nowrap">{total}</td>
        <td className="p-3">{formatDateTime(order.requested_at)}</td>
        <td className="p-3">{order.requested_delivery_date ? formatDate(order.requested_delivery_date) : <span className="text-muted">Sin fecha</span>}</td>
        <td className="p-3">{invoices}</td>
        <td className="p-3"><div className="flex min-w-72 flex-wrap justify-end gap-2">{invoiceButton}{repeatButton}{editButton}{deleteButton}</div>{dialog}</td>
      </tr>
    )
  }

  return (
    <Card className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {showCompany && company}
        {contact}
        {status}
      </div>
      <ErrorMessage error={changeStatus.error} />
      {items}
      <div className="text-sm">Total: {total}</div>
      <p className="text-sm text-muted">
        Pedido el {formatDateTime(order.requested_at)} ·{' '}
        {order.requested_delivery_date ? `entrega ${formatDate(order.requested_delivery_date)}` : 'sin fecha de entrega'}
      </p>
      {invoices}
      {order.notes && <p className="text-sm">{order.notes}</p>}
      <div className="flex items-center justify-between">
        {voiceNote || <span />}
        <div className="flex flex-wrap justify-end gap-2">{invoiceButton}{repeatButton}{editButton}{deleteButton}</div>
      </div>
      {dialog}
    </Card>
  )
}
