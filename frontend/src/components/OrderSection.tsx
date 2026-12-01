import { useState } from 'react'
import { useOrders } from '@/lib/hooks'
import OrderCard from './OrderCard'
import Pagination from './Pagination'
import { EmptyState, ErrorMessage, Spinner } from './ui'

/** The orders of one company or of one contact, for their detail pages. */
export default function OrderSection({ companyId, contactId }: { companyId?: string; contactId?: string }) {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useOrders({ company_id: companyId, contact_id: contactId, page })
  return (
    <section className="mb-6">
      <h2 className="mb-3 text-lg font-semibold">Pedidos</h2>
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
