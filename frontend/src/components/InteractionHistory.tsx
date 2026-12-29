import { useState } from 'react'
import { useInteractions } from '@/lib/hooks'
import InteractionItem from './InteractionItem'
import Pagination from './Pagination'
import { EmptyState, ErrorMessage, Spinner } from './ui'

/** Every interaction of one company or of one contact, page by page, for their detail pages. */
export default function InteractionHistory({ companyId, contactId }: { companyId?: string; contactId?: string }) {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useInteractions({ company_id: companyId, contact_id: contactId, page })
  // Deleting the only interaction of the last page leaves it empty: go back to the previous one
  if (page > 1 && data?.page === page && data.items.length === 0) setPage(page - 1)
  return (
    <>
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data?.total === 0 ? <EmptyState>Sin interacciones todavía.</EmptyState> : (
        <div className="flex flex-col gap-3">
          {data?.items.map((i) => <InteractionItem key={i.id} item={i} showCompany={false} />)}
        </div>
      )}
      <Pagination data={data} page={page} onChange={setPage} />
    </>
  )
}
