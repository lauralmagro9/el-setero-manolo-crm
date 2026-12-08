import { DndContext, PointerSensor, TouchSensor, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Card, ErrorMessage, PageHeader, Select, Spinner } from '@/components/ui'
import { moveCompany, moveContact, usePipeline } from '@/lib/hooks'
import { CUSTOMER_STATUSES, type CustomerStatus, type PipelineCard } from '@/lib/types'
import { cn } from '@/lib/utils'

/** Drag id of a card: kind and id, since a company and a contact could share nothing else. */
const dragId = (card: PipelineCard) => `${card.kind}:${card.id}`

function CustomerCard({ card, showKind }: { card: PipelineCard; showKind: boolean }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({ id: dragId(card) })
  const to = card.kind === 'empresa' ? `/crm/empresas/${card.id}` : `/crm/contactos/${card.id}`
  return (
    <div
      ref={setNodeRef} {...listeners} {...attributes}
      style={{ transform: transform ? `translate(${transform.x}px, ${transform.y}px)` : undefined, touchAction: 'none' }}
      className={cn('cursor-grab', isDragging && 'z-10 opacity-80')}
    >
      <Card className="p-3">
        <Link to={to} className="font-medium hover:underline" onPointerDown={(e) => e.stopPropagation()}>
          {card.name}
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
          {showKind && <Badge>{card.kind === 'empresa' ? 'Empresa' : 'Particular'}</Badge>}
          {card.city && <span>{card.city}</span>}
        </div>
      </Card>
    </div>
  )
}

function Column({ status, cards, showKind }: { status: CustomerStatus; cards: PipelineCard[]; showKind: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: status })
  return (
    <section
      ref={setNodeRef}
      className={cn('flex w-64 shrink-0 flex-col gap-2 rounded-xl border border-border p-2', isOver ? 'bg-primary-soft' : 'bg-background')}
    >
      <h2 className="flex items-center justify-between px-1 text-sm font-semibold">
        {status} <span className="rounded-full bg-accent px-2 text-xs text-accent-foreground">{cards.length}</span>
      </h2>
      {cards.map((c) => <CustomerCard key={dragId(c)} card={c} showKind={showKind} />)}
    </section>
  )
}

/** Kanban of companies and private customers by status; drag a card to another column to change it. */
export default function PipelinePage() {
  const queryClient = useQueryClient()
  const [kind, setKind] = useState<PipelineCard['kind'] | ''>('')
  const { data, isLoading, error } = usePipeline(kind)
  const [moveError, setMoveError] = useState<unknown>(null)
  // A short press scrolls the page on touch screens; a long press starts the drag
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }),
  )
  const key = ['pipeline', kind]

  async function onDragEnd(event: DragEndEvent) {
    const status = event.over?.id as CustomerStatus | undefined
    const previous = queryClient.getQueryData<PipelineCard[]>(key)
    const card = previous?.find((c) => dragId(c) === String(event.active.id))
    if (!status || !previous || !card || card.customer_status === status) return
    // Optimistic update; undone if the API refuses
    queryClient.setQueryData<PipelineCard[]>(key, previous.map((c) => (c === card ? { ...c, customer_status: status } : c)))
    setMoveError(null)
    try {
      await (card.kind === 'empresa' ? moveCompany(card.id, status) : moveContact(card.id, status))
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['pipeline'] })
    } catch (e) {
      queryClient.setQueryData(key, previous)
      setMoveError(e)
    }
  }

  if (isLoading) return <Spinner />
  return (
    <>
      <PageHeader
        title="Pipeline de clientes"
        actions={(
          <Select aria-label="Qué mostrar" value={kind} onChange={(e) => setKind(e.target.value as PipelineCard['kind'] | '')}>
            <option value="">Empresas y particulares</option>
            <option value="empresa">Solo empresas</option>
            <option value="particular">Solo particulares</option>
          </Select>
        )}
      />
      <ErrorMessage error={error ?? moveError} />
      <p className="mb-3 text-sm text-muted">
        Arrastra una tarjeta a otra columna para cambiar su estado (en el móvil, mantén pulsado). Los contactos de una
        empresa no aparecen: comparten el estado de su empresa.
      </p>
      <DndContext sensors={sensors} onDragEnd={onDragEnd}>
        <div className="-mx-4 flex gap-3 overflow-x-auto px-4 pb-4 md:mx-0 md:px-0">
          {CUSTOMER_STATUSES.map((s) => (
            <Column key={s} status={s} showKind={kind === ''} cards={data?.filter((c) => c.customer_status === s) ?? []} />
          ))}
        </div>
      </DndContext>
    </>
  )
}
