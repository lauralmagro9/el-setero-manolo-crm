import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useOrders } from '@/lib/hooks'
import OrderCard from './OrderCard'
import Pagination from './Pagination'
import { Button, EmptyState, ErrorMessage, Spinner } from './ui'

/** The orders of one company or of one contact, for their detail pages. */
export default function OrderSection({ companyId, contactId, onNew }: { companyId?: string; contactId?: string; onNew?: () => void }) {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useOrders({ company_id: companyId, contact_id: contactId, page })
  return (
    <section className="mb-6">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Pedidos</h2>
        {onNew && <Button variant="outline" onClick={onNew}><Plus className="size-4" /> Nuevo pedido</Button>}
      </div>
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data?.items.length === 0 ? <EmptyState>Sin pedidos todavía.</EmptyState> : (
        <div className="flex flex-col gap-3">
          {data?.items.map((o) => <OrderCard key={o.id} order={o} showCompany={!companyId} />)}
        </div>
      )}
      <Pagination data={data} page={page} onChange={setPage} />
    </section>
  )
}
