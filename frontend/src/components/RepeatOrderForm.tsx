import { useProducts } from '@/lib/hooks'
import type { Order } from '@/lib/types'
import NewOrderForm from './NewOrderForm'
import { ErrorMessage, Spinner } from './ui'

/** A new order with the customer, products, quantities and prices of an earlier one, to review before saving it. */
export default function RepeatOrderForm({ order, onDone }: { order: Order; onDone: () => void }) {
  const { data, isLoading, error } = useProducts({ activeOnly: true })
  if (isLoading) return <Spinner />
  if (!data) return <ErrorMessage error={error} />
  const active = new Set(data.map((p) => p.id))
  const missing = order.items.filter((i) => !active.has(i.product_id))
  const items = order.items.filter((i) => active.has(i.product_id)).map((i) => ({
    product_id: i.product_id, quantity: String(Number(i.quantity)), unit: i.unit,
    price: i.agreed_unit_price_after_tax ? String(Number(i.agreed_unit_price_after_tax)) : '',
  }))
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted">Copia del pedido anterior. Revisa cantidades y precios, y pon la nueva fecha de entrega.</p>
      {missing.length > 0 && (
        <p className="rounded-lg bg-primary-soft p-3 text-sm">No se han copiado, porque ya no están activos: {missing.map((i) => i.product_name).join(', ')}.</p>
      )}
      <NewOrderForm onDone={onDone} initial={{ company_id: order.company_id, contact_id: order.contact_id, items }} />
    </div>
  )
}
