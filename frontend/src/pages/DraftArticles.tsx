import { useState } from 'react'
import { Link } from 'react-router-dom'
import Pagination from '@/components/Pagination'
import SectionTabs from '@/components/SectionTabs'
import { Badge, Card, EmptyState, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { ARTICLE_STATUS, articlePreview } from '@/lib/articles'
import { useArticles } from '@/lib/hooks'
import { BLOG_TABS } from '@/lib/sections'
import type { ArticleStatus } from '@/lib/types'
import { formatDateTime } from '@/lib/utils'

const DRAFT_STATUSES: ArticleStatus[] = ['borrador', 'terminado']

/** Blog drafts: articles being recorded and those finished that WordPress has not received yet. */
export default function DraftArticlesPage() {
  const [page, setPage] = useState(1)
  const articles = useArticles({ statuses: DRAFT_STATUSES, page })

  return (
    <>
      <PageHeader title="Blog" />
      <SectionTabs tabs={BLOG_TABS} />
      <div className="flex flex-col gap-3">
        <ErrorMessage error={articles.error} />
        {articles.isLoading ? <Spinner /> : articles.data?.items.length === 0 ? (
          <EmptyState>No hay borradores.</EmptyState>
        ) : articles.data?.items.map((a) => (
          <Link key={a.id} to={`/blog/${a.id}`}>
            <Card className="flex flex-col gap-2 hover:bg-primary-soft">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                <span>{formatDateTime(a.created_at)} · {a.recordings.length} {a.recordings.length === 1 ? 'audio' : 'audios'}{a.has_image && ' · con foto'}</span>
                <Badge tone={ARTICLE_STATUS[a.status].tone}>{ARTICLE_STATUS[a.status].label}</Badge>
              </div>
              <p className="text-sm">{articlePreview(a)}</p>
            </Card>
          </Link>
        ))}
        <Pagination data={articles.data} page={page} onChange={setPage} />
      </div>
    </>
  )
}
