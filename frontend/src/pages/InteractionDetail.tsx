import { ArrowLeft } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import InteractionItem from '@/components/InteractionItem'
import { ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { useInteraction } from '@/lib/hooks'

/** One interaction or voice note: where the alerts and the orders made from it lead. */
export default function InteractionDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data, isLoading, error } = useInteraction(id)
  return (
    <>
      <Link to="/crm/interacciones" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:underline"><ArrowLeft className="size-4" /> Notas</Link>
      <PageHeader title="Nota" />
      <ErrorMessage error={error} />
      {isLoading && <Spinner />}
      {data && !error && <InteractionItem item={data} onDeleted={() => navigate('/crm/interacciones', { replace: true })} />}
    </>
  )
}
