import { Plus, Trash2 } from 'lucide-react'
import { useProducts } from '@/lib/hooks'
import type { LastPrice } from '@/lib/types'
import { formatDate, productLabel } from '@/lib/utils'
import { useMarkUnsaved } from './modalGuard'
import { Button, Input, Select } from './ui'

/** A line being edited: `id` is the existing order line (absent for new ones), `said` what the customer called the product. */
export interface EditableItem {
  id?: string
  product_id: string
  said?: string | null
  quantity: string
  unit: string
  price?: string // agreed price, VAT included; empty: not agreed yet
}

/** True when every line has a product and a positive quantity (and there is at least one). */
export function itemsAreComplete(items: EditableItem[]): boolean {
  return items.length > 0 && items.every((i) => i.product_id && Number(i.quantity) > 0)
}

const eur = (v: string) => new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR', maximumFractionDigits: 4 }).format(Number(v))

/** What the customer last paid for the product of a line; it can be copied when it is per the same unit. */
function LastPriceHint({ last, item, onUse }: { last: LastPrice; item: EditableItem; onUse: (price: string) => void }) {
  const price = String(Number(last.agreed_unit_price_after_tax))
  const usable = last.unit === item.unit && Number(item.price || NaN) !== Number(price)
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted">
      Último precio: {eur(price)}/{last.unit} ({formatDate(last.requested_at)})
      {usable && <button type="button" className="min-h-8 font-semibold text-primary underline" onClick={() => onUse(price)}>Usar</button>}
    </p>
  )
}

/** Edit the products and quantities of an order or a draft: change the product, the quantity, add or remove lines. */
export default function ItemsEditor({ items, onChange, withPrice = false, lastPrices = [] }: {
  items: EditableItem[]; onChange: (items: EditableItem[]) => void; withPrice?: boolean
  /** Latest prices of the customer, shown next to the price of each line. */
  lastPrices?: LastPrice[]
}) {
  const markUnsaved = useMarkUnsaved()
  const products = useProducts({ activeOnly: true })
  const set = (index: number, patch: Partial<EditableItem>) =>
    onChange(items.map((item, i) => (i === index ? { ...item, ...patch } : item)))
  const pick = (index: number, productId: string) =>
    set(index, { product_id: productId, price: '', unit: products.data?.find((p) => p.id === productId)?.base_unit ?? items[index].unit })

  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1 text-sm font-medium">Productos</legend>
      {items.map((item, index) => {
        const last = withPrice && lastPrices.find((p) => p.product_id === item.product_id)
        return (
        <div key={item.id ?? index} className="flex flex-col gap-1 rounded-lg border border-border p-2">
          {item.said && !item.product_id && <p className="text-xs text-muted">Dijo: «{item.said}»</p>}
          <div className="grid grid-cols-[1fr_5rem_auto] items-center gap-2">
            <Select aria-label="Producto" className="col-span-full" value={item.product_id} onChange={(e) => pick(index, e.target.value)}>
              <option value="">Elige un producto…</option>
              {products.data?.map((p) => <option key={p.id} value={p.id}>{productLabel(p)}</option>)}
            </Select>
            <Input
              aria-label="Cantidad" type="number" min="0" step="0.001" inputMode="decimal" placeholder="Cant."
              value={item.quantity} onChange={(e) => set(index, { quantity: e.target.value })}
            />
            <Input aria-label="Unidad" value={item.unit} onChange={(e) => set(index, { unit: e.target.value })} />
            <button
              type="button" aria-label="Quitar producto" onClick={() => onChange(items.filter((_, i) => i !== index))}
              className="rounded-lg p-2 hover:bg-primary-soft"
            >
              <Trash2 className="size-4" />
            </button>
          </div>
          {withPrice && (
            <Input
              aria-label="Precio acordado por unidad" type="number" min="0" step="0.0001" inputMode="decimal"
              placeholder="Precio acordado por unidad (€)" value={item.price ?? ''} onChange={(e) => set(index, { price: e.target.value })}
            />
          )}
          {last && <LastPriceHint last={last} item={item} onUse={(price) => { set(index, { price }); markUnsaved() }} />}
        </div>
        )
      })}
      <Button type="button" variant="outline" className="self-start" onClick={() => onChange([...items, { product_id: '', quantity: '', unit: 'kg' }])}>
        <Plus className="size-4" /> Añadir producto
      </Button>
    </fieldset>
  )
}
