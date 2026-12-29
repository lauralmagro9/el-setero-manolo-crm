import { Pencil } from 'lucide-react'
import { useState } from 'react'
import { useOrderDrafts } from '@/lib/hooks'
import OrderDraftForm from './OrderDraftForm'
import { Badge, Button, Card, Modal } from './ui'

/** Orders the agent found in a note with data missing, to complete them. Hidden when there are none. */
export default function OrderDrafts() {
  const { data } = useOrderDrafts()
  const [completing, setCompleting] = useState<string | null>(null)
  if (!data?.length && !completing) return null
  return (
    <section className="mb-6">
      <h2 className="mb-2 font-semibold">Pedidos por completar</h2>
      <div className="flex flex-col gap-3">
        {data?.map((d) => (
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
      {completing && (
        <Modal title="Completar pedido" onClose={() => setCompleting(null)}>
          <OrderDraftForm draftId={completing} onDone={() => setCompleting(null)} />
        </Modal>
      )}
    </section>
  )
}
