import { useState } from 'react'
import MemoCard from '@/components/MemoCard'
import Pagination from '@/components/Pagination'
import SectionTabs from '@/components/SectionTabs'
import { EmptyState, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { useVoiceMemos } from '@/lib/hooks'
import { NOTES_TABS } from '@/lib/sections'
import { todayInput } from '@/lib/utils'

/** Voice notes recorded before today, newest first, 25 per page. */
export default function OldNotesPage() {
  const [page, setPage] = useState(1)
  const memos = useVoiceMemos({ recorded_before: todayInput(), page })

  return (
    <>
      <PageHeader title="Notas de voz" />
      <SectionTabs tabs={NOTES_TABS} />
      <div className="mx-auto flex max-w-xl flex-col gap-3">
        <ErrorMessage error={memos.error} />
        {memos.isLoading ? <Spinner /> : memos.data?.items.length === 0 ? (
          <EmptyState>No hay notas de días anteriores.</EmptyState>
        ) : memos.data?.items.map((m) => <MemoCard key={m.id} memo={m} />)}
        <Pagination data={memos.data} page={page} onChange={setPage} />
      </div>
    </>
  )
}
