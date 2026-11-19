import { Button } from '@/components/ui'
import type { Page } from '@/lib/types'

/** Previous / next buttons for a paginated listing; renders nothing when everything fits in one page. */
export default function Pagination({ data, page, onChange }: {
  data: Pick<Page<unknown>, 'total' | 'page_size'> | undefined; page: number; onChange: (page: number) => void
}) {
  if (!data || data.total <= data.page_size) return null
  const pages = Math.max(1, Math.ceil(data.total / data.page_size))
  return (
    <div className="mt-4 flex items-center justify-end gap-2 text-sm">
      <Button variant="outline" disabled={page <= 1} onClick={() => onChange(page - 1)}>Anterior</Button>
      <span>{page} / {pages}</span>
      <Button variant="outline" disabled={page >= pages} onClick={() => onChange(page + 1)}>Siguiente</Button>
    </div>
  )
}
