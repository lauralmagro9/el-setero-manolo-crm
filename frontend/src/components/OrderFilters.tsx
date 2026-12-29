import { X } from 'lucide-react'
import { useProducts, type OrderFilters as Filters } from '@/lib/hooks'
import { ORDER_STATUSES, type OrderStatus } from '@/lib/types'
import { productLabel } from '@/lib/utils'
import { CompanySelect } from './CustomerSelect'
import { ORDER_TONE } from './orderTone'
import { Button, Field, Input, Select, ToggleChip } from './ui'

/** Filters of the orders page: several statuses at once, company, product and range of delivery dates. */
export default function OrderFilters({ value, onChange }: { value: Filters; onChange: (next: Filters) => void }) {
  const products = useProducts()
  const statuses = value.statuses ?? []
  // Any change goes back to the first page
  const set = (patch: Filters) => onChange({ ...value, ...patch, page: 1 })
  const toggle = (s: OrderStatus) => set({ statuses: statuses.includes(s) ? statuses.filter((x) => x !== s) : [...statuses, s] })
  const active = statuses.length > 0 || value.company_id || value.product_id || value.delivery_from || value.delivery_to
  return (
    <div className="mb-4 flex flex-col gap-3">
      <div role="group" aria-label="Estados" className="flex flex-wrap items-center gap-2">
        {ORDER_STATUSES.map((s) => (
          <ToggleChip key={s} tone={ORDER_TONE[s]} on={statuses.includes(s)} onClick={() => toggle(s)}>{s}</ToggleChip>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <CompanySelect label="Empresa" placeholder="Todas" value={value.company_id ?? ''} onChange={(id) => set({ company_id: id })} />
        <Field label="Producto">
          <Select value={value.product_id ?? ''} onChange={(e) => set({ product_id: e.target.value })}>
            <option value="">Todos</option>
            {products.data?.map((p) => <option key={p.id} value={p.id}>{productLabel(p)}</option>)}
          </Select>
        </Field>
        <Field label="Entrega desde"><Input type="date" value={value.delivery_from ?? ''} onChange={(e) => set({ delivery_from: e.target.value })} /></Field>
        <Field label="Entrega hasta"><Input type="date" value={value.delivery_to ?? ''} onChange={(e) => set({ delivery_to: e.target.value })} /></Field>
      </div>
      {active && <Button variant="ghost" className="min-h-9 self-start" onClick={() => onChange({ page: 1 })}><X className="size-4" /> Quitar filtros</Button>}
    </div>
  )
}
