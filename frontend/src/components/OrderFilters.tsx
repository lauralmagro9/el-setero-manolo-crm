import { X } from 'lucide-react'
import { useRef, useState } from 'react'
import { useCompanies, useProducts, type OrderFilters as Filters } from '@/lib/hooks'
import { ORDER_STATUSES, type OrderStatus } from '@/lib/types'
import { productLabel } from '@/lib/utils'
import { ORDER_TONE } from './orderTone'
import { Button, Field, Input, Select, ToggleChip } from './ui'

/** Company to filter by: type part of its name and pick it from the list. */
function CompanyFilter({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const companies = useCompanies({ search: text, page_size: 8 })
  const choose = (id: string, name: string) => { onChange(id); setText(name); setOpen(false) }
  return (
    <div ref={box} className="relative" onBlur={(e) => {
      if (box.current?.contains(e.relatedTarget)) return
      setOpen(false)
      if (!value) setText('')
    }}>
      <Field label="Empresa">
        <Input value={text} placeholder="Todas" autoComplete="off" onFocus={() => setOpen(true)}
          onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
          onChange={(e) => { setText(e.target.value); setOpen(true); if (value) onChange('') }} />
      </Field>
      {value && (
        <button type="button" aria-label="Quitar empresa" className="absolute right-2 bottom-2 rounded-lg p-1.5 hover:bg-primary-soft"
          onClick={() => { onChange(''); setText('') }}><X className="size-4" /></button>
      )}
      {open && !value && (
        <ul className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-border bg-card shadow-lg">
          {companies.data?.items.map((c) => (
            <li key={c.id}>
              <button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-primary-soft" onClick={() => choose(c.id, c.name)}>{c.name}</button>
            </li>
          ))}
          {companies.data?.items.length === 0 && <li className="px-3 py-2 text-sm text-muted">Sin resultados</li>}
        </ul>
      )}
    </div>
  )
}

/** Filters of the orders page: several statuses at once, company, product and range of delivery dates. */
export default function OrderFilters({ value, onChange }: { value: Filters; onChange: (next: Filters) => void }) {
  const products = useProducts()
  const [cleared, setCleared] = useState(0) // a new key empties the text of the company filter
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
        <CompanyFilter key={cleared} value={value.company_id ?? ''} onChange={(id) => set({ company_id: id })} />
        <Field label="Producto">
          <Select value={value.product_id ?? ''} onChange={(e) => set({ product_id: e.target.value })}>
            <option value="">Todos</option>
            {products.data?.map((p) => <option key={p.id} value={p.id}>{productLabel(p)}</option>)}
          </Select>
        </Field>
        <Field label="Entrega desde"><Input type="date" value={value.delivery_from ?? ''} onChange={(e) => set({ delivery_from: e.target.value })} /></Field>
        <Field label="Entrega hasta"><Input type="date" value={value.delivery_to ?? ''} onChange={(e) => set({ delivery_to: e.target.value })} /></Field>
      </div>
      {active && <Button variant="ghost" className="min-h-9 self-start" onClick={() => { onChange({ page: 1 }); setCleared((n) => n + 1) }}><X className="size-4" /> Quitar filtros</Button>}
    </div>
  )
}
