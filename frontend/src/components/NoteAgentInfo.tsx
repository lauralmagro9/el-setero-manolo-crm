import { Bot, MessageCircleQuestion } from 'lucide-react'
import { useState } from 'react'
import { answerNoteQuestion, useApiMutation, useNoteActions } from '@/lib/hooks'
import type { AgentQuestion } from '@/lib/types'
import { formatDateTime } from '@/lib/utils'
import { Button, ErrorMessage, Input } from './ui'

/** Spanish names of the notes agent tools, for the list of what it did. */
const TOOL_LABELS: Record<string, string> = {
  record_interaction: 'Rellenó la interacción', create_company: 'Creó la empresa', create_contact: 'Creó el contacto',
  set_customer_status: 'Cambió el estado del cliente', update_contact_details: 'Propuso cambiar datos del contacto',
  update_summary: 'Actualizó el resumen', add_fact: 'Anotó un dato', replace_fact: 'Sustituyó un dato', archive_fact: 'Archivó un dato',
  create_order: 'Creó un pedido', save_order_draft: 'Guardó un borrador de pedido', set_order_status: 'Cambió el estado del pedido',
  update_order_lines: 'Cambió las líneas del pedido', create_task: 'Creó una tarea', close_task: 'Cerró una tarea',
  ask_user: 'Preguntó', find_customer: 'Buscó cliente', find_product: 'Buscó producto', get_stock: 'Miró el stock',
  get_customer_orders: 'Miró los pedidos', get_pending_invoices: 'Miró las facturas pendientes', get_customer_profile: 'Leyó la ficha',
}

/** Answer box for the question the agent asked about a note; the next run of the agent picks the answer up. */
export function QuestionAnswer({ interactionId, question }: { interactionId: string; question: AgentQuestion }) {
  const [answer, setAnswer] = useState('')
  const send = useApiMutation((text: string) => answerNoteQuestion(interactionId, text))
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-accent p-3 text-sm">
      <p className="flex items-start gap-2 font-medium"><MessageCircleQuestion className="mt-0.5 size-4 shrink-0 text-accent-strong" /> {question.question}</p>
      {question.options.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {question.options.map((o) => (
            <Button key={o} variant="outline" className="min-h-9" loading={send.isPending && send.variables === o} onClick={() => send.mutate(o)}>{o}</Button>
          ))}
        </div>
      )}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); send.mutate(answer) }}>
        <Input className="min-w-0 flex-1" placeholder="Otra respuesta" value={answer} onChange={(e) => setAnswer(e.target.value)} aria-label="Respuesta" />
        <Button type="submit" disabled={!answer.trim()} loading={send.isPending && send.variables === answer}>Responder</Button>
      </form>
      <ErrorMessage error={send.error} />
    </div>
  )
}

/** What the notes agent did with a note, loaded when opened. */
export function AgentActions({ interactionId }: { interactionId: string }) {
  const [open, setOpen] = useState(false)
  const { data } = useNoteActions(interactionId, open)
  const changes = (data ?? []).filter((a) => !a.tool.startsWith('find_') && !a.tool.startsWith('get_'))
  return (
    <details className="text-sm" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="flex cursor-pointer items-center gap-1 text-muted"><Bot className="size-4" /> Lo que hizo el agente</summary>
      {data && (changes.length === 0 ? <p className="mt-2 text-muted">No cambió nada.</p> : (
        <ul className="mt-2 flex flex-col gap-1">
          {changes.map((a) => (
            <li key={a.id}>
              <span className="font-medium">{TOOL_LABELS[a.tool] ?? a.tool}</span>
              {a.result && 'error' in a.result && <span className="text-danger"> (falló)</span>}
              {a.result && 'proposal_id' in a.result && <span className="text-muted"> (propuesta)</span>}
              {a.reasoning && <span className="text-muted"> · {a.reasoning}</span>}
              <span className="text-xs text-muted"> · {formatDateTime(a.created_at)}</span>
            </li>
          ))}
        </ul>
      ))}
    </details>
  )
}
