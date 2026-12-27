import { Pencil, Plus } from 'lucide-react'
import { useState } from 'react'
import NewOrderForm from '@/components/NewOrderForm'
import OrderCard from '@/components/OrderCard'
import OrderDraftForm from '@/components/OrderDraftForm'
import OrderFilters from '@/components/OrderFilters'
import { Badge, Button, Card, EmptyState, ErrorMessage, Modal, PageHeader, Spinner } from '@/components/ui'
import { useOrderDrafts, useOrders, type OrderFilters as Filters } from '@/lib/hooks'

/** Customer orders (the ones the order agent creates from voice notes, and the ones edited by hand). */
export default function OrdersPage() {
  const [filters, setFilters] = useState<Filters>({ page: 1 })
  const [completing, setCompleting] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const drafts = useOrderDrafts()
  const { data, isLoading, error } = useOrders(filters)
  const page = filters.page ?? 1
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  return (
    <>
      <PageHeader title="Pedidos" actions={<Button onClick={() => setCreating(true)}><Plus className="size-4" /> Nuevo pedido</Button>} />
      {!!drafts.data?.length && (
        <section className="mb-6">
          <h2 className="mb-2 font-semibold">Pedidos por completar</h2>
          <div className="flex flex-col gap-3">
            {drafts.data.map((d) => (
              <Card key={d.id} className="flex flex-col gap-2 border-accent">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="font-semibold">{d.company?.name ?? (d.contact ? `${d.contact.first_name} ${d.contact.last_name ?? ''} (particular)` : 'Cliente sin identificar')}</span>
                  <Badge tone="yellow">Incompleto</Badge>
                </div>
                <p className="text-sm text-muted">Falta: {d.missing.join(', ')}</p>
                <div className="flex justify-end">
                  <Button className="min-h-9" onClick={() => setCompleting(d.id)}><Pencil className="size-4" /> Completar</Button>
                </div>
              </Card>
            ))}
          </div>
        </section>
      )}
      <OrderFilters value={filters} onChange={setFilters} />
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data?.items.length === 0 ? <EmptyState>No hay pedidos.</EmptyState> : (
        <>
          {/* Desktop: table */}
          <div className="hidden overflow-x-auto rounded-xl border border-border bg-card md:block">
            <table className="w-full text-left text-sm">
              <thead className="bg-primary-soft text-muted">
                <tr>
                  <th className="p-3">Cliente</th><th className="p-3">Estado</th><th className="p-3">Productos y precio acordado</th><th className="p-3 text-right">Total</th>
                  <th className="p-3">Pedido el</th><th className="p-3">Entrega</th><th className="p-3">Documentos</th>
                  <th className="p-3"><span className="sr-only">Acciones</span></th>
                </tr>
              </thead>
              <tbody>{data?.items.map((o) => <OrderCard key={o.id} order={o} asRow />)}</tbody>
            </table>
          </div>
          {/* Phone: cards */}
          <div className="flex flex-col gap-3 md:hidden">
            {data?.items.map((o) => <OrderCard key={o.id} order={o} />)}
          </div>
        </>
      )}
      {data && data.total > data.page_size && (
        <div className="mt-4 flex items-center justify-end gap-2 text-sm">
          <Button variant="outline" disabled={page <= 1} onClick={() => setFilters({ ...filters, page: page - 1 })}>Anterior</Button>
          <span>{page} / {pages}</span>
          <Button variant="outline" disabled={page >= pages} onClick={() => setFilters({ ...filters, page: page + 1 })}>Siguiente</Button>
        </div>
      )}
      {creating && (
        <Modal title="Nuevo pedido" onClose={() => setCreating(false)}>
          <NewOrderForm onDone={() => setCreating(false)} />
        </Modal>
      )}
      {completing && (
        <Modal title="Completar pedido" onClose={() => setCompleting(null)}>
          <OrderDraftForm draftId={completing} onDone={() => setCompleting(null)} />
        </Modal>
      )}
    </>
  )
}
