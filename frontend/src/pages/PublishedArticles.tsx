import { ExternalLink, Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import Pagination from '@/components/Pagination'
import SectionTabs from '@/components/SectionTabs'
import { Badge, Button, EmptyState, ErrorMessage, Field, Input, PageHeader, Spinner } from '@/components/ui'
import { articlePreview } from '@/lib/articles'
import { useArticles, useDebounced } from '@/lib/hooks'
import { BLOG_TABS } from '@/lib/sections'
import { formatDate } from '@/lib/utils'

const EMPTY_FILTERS = { search: '', from: '', to: '' }

/** Articles already sent to WordPress, as a table that can be filtered by publication date and text. */
export default function PublishedArticlesPage() {
  const [filters, setFilters] = useState(EMPTY_FILTERS)
  const [page, setPage] = useState(1)
  const search = useDebounced(filters.search)
  const articles = useArticles({
    statuses: ['publicado'], search, published_from: filters.from, published_to: filters.to, page,
  })
  const hasFilters = Object.values(filters).some(Boolean)

  function update(change: Partial<typeof EMPTY_FILTERS>) {
    setFilters({ ...filters, ...change })
    setPage(1)
  }

  return (
    <>
      <PageHeader title="Blog" />
      <SectionTabs tabs={BLOG_TABS} />
      <div className="mb-4 grid gap-2 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end">
        <div className="relative">
          <Search className="absolute top-3.5 left-3 size-4 text-muted" />
          <Input className="pl-9" placeholder="Buscar en el texto…" aria-label="Buscar en el texto" value={filters.search}
            onChange={(e) => update({ search: e.target.value })} />
        </div>
        <Field label="Desde">
          <Input type="date" value={filters.from} max={filters.to || undefined} onChange={(e) => update({ from: e.target.value })} />
        </Field>
        <Field label="Hasta">
          <Input type="date" value={filters.to} min={filters.from || undefined} onChange={(e) => update({ to: e.target.value })} />
        </Field>
        <Button variant="outline" disabled={!hasFilters} onClick={() => { setFilters(EMPTY_FILTERS); setPage(1) }}>Limpiar</Button>
      </div>
      <ErrorMessage error={articles.error} />
      {articles.isLoading ? <Spinner /> : articles.data?.items.length === 0 ? (
        <EmptyState>{hasFilters ? 'Ningún artículo coincide con los filtros.' : 'Todavía no hay artículos publicados.'}</EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-primary-soft text-xs uppercase text-muted">
              <tr>
                <th className="px-4 py-3 font-semibold">Publicado</th>
                <th className="px-4 py-3 font-semibold">Artículo</th>
                <th className="px-4 py-3 text-right font-semibold">Audios</th>
                <th className="px-4 py-3 font-semibold"><span className="sr-only">WordPress</span></th>
              </tr>
            </thead>
            <tbody>
              {articles.data?.items.map((a) => (
                <tr key={a.id} className="border-b border-border last:border-0 hover:bg-primary-soft">
                  <td className="whitespace-nowrap px-4 py-3 align-top">
                    <Link to={`/blog/${a.id}`} className="font-medium underline-offset-2 hover:underline">
                      {a.published_at ? formatDate(a.published_at) : '—'}
                    </Link>
                  </td>
                  <td className="min-w-64 px-4 py-3">
                    {articlePreview(a, 120)}
                    {a.merged && (
                      <div className="mt-1.5 flex items-center gap-2">
                        <Badge tone="yellow">Fusionado en otro post</Badge>
                        {a.wp_post_link && (
                          <a href={a.wp_post_link} target="_blank" rel="noreferrer" className="text-xs underline">Ver post</a>
                        )}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{a.recordings.length}</td>
                  <td className="px-4 py-3 text-right">
                    {a.wp_post_link && (
                      <a href={a.wp_post_link} target="_blank" rel="noreferrer" aria-label="Abrir en WordPress"
                        className="inline-flex rounded-lg p-2 hover:bg-card"><ExternalLink className="size-4" /></a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pagination data={articles.data} page={page} onChange={setPage} />
    </>
  )
}
