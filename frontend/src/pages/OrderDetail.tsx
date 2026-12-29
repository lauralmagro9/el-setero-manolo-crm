import { ArrowLeft } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import OrderCard from '@/components/OrderCard'
import { ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { useOrder } from '@/lib/hooks'

/** One order: where the alerts, the delivery notes and the invoices lead. */
export default function OrderDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data, isLoading, error } = useOrder(id)
  return (
    <>
      <Link to="/crm/pedidos" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:underline"><ArrowLeft className="size-4" /> Pedidos</Link>
      <PageHeader title="Pedido" />
      <ErrorMessage error={error} />
      {isLoading && <Spinner />}
      {data && !error && <OrderCard order={data} onDeleted={() => navigate('/crm/pedidos', { replace: true })} />}
    </>
  )
}
