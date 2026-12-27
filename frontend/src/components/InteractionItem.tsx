import { Mic, Pencil } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { saveInteraction, useApiMutation, useCompanies } from '@/lib/hooks'
import type { Interaction } from '@/lib/types'
import { formatDateTime, fullName } from '@/lib/utils'
import DeleteButton from './DeleteButton'
import InteractionForm from './InteractionForm'
import { AgentActions, QuestionAnswer } from './NoteAgentInfo'
import { Badge, Button, Card, ErrorMessage, Modal, Select } from './ui'

const statusTone = { pendiente: 'yellow', procesando: 'yellow', procesada: 'green', requiere_respuesta: 'yellow', error: 'red' } as const
const statusLabel = { pendiente: 'pendiente', procesando: 'procesando', procesada: 'procesada', requiere_respuesta: 'espera tu respuesta', error: 'error' } as const

/** One interaction: header, summary/transcript and, for unassigned notes, a company picker. */
export default function InteractionItem({ item, showCompany = true }: { item: Interaction; showCompany?: boolean }) {
  const [companyId, setCompanyId] = useState('')
  const [editing, setEditing] = useState(false)
  const companies = useCompanies({ page_size: 100 })
  const assign = useApiMutation(() => saveInteraction(item.id, { company_id: companyId }))
  const isVoice = item.source === 'nota_de_voz'

  return (
    <Card className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {isVoice && <Mic className="size-4 text-primary" aria-label="Nota de voz" />}
        <span className="font-semibold">{item.type}</span>
        <span className="text-muted">{formatDateTime(item.occurred_at)}</span>
        <Badge tone={statusTone[item.processing_status]}>{statusLabel[item.processing_status]}</Badge>
        {item.is_incident && <Badge tone="red">Incidencia</Badge>}
      </div>
      {showCompany && (item.company ? (
        <Link to={`/crm/empresas/${item.company.id}`} className="font-medium text-primary underline-offset-2 hover:underline">
          {item.company.name}
          {item.contact && ` · ${fullName(item.contact.first_name, item.contact.last_name)}`}
        </Link>
      ) : item.contact && (
        <Link to={`/crm/contactos/${item.contact.id}`} className="font-medium text-primary underline-offset-2 hover:underline">
          {fullName(item.contact.first_name, item.contact.last_name)}
        </Link>
      ))}
      {item.summary && <p>{item.summary}</p>}
      {item.transcript && (
        <blockquote className="whitespace-pre-wrap rounded-lg border-l-4 border-accent bg-primary-soft p-3 text-sm">{item.transcript}</blockquote>
      )}
      {item.notes && <p className="text-sm text-muted">{item.notes}</p>}
      {item.agent_question && item.agent_answer === null && <QuestionAnswer interactionId={item.id} question={item.agent_question} />}
      {item.agent_question && item.agent_answer !== null && (
        <p className="text-sm text-muted">El agente preguntó «{item.agent_question.question}» · respuesta: <b>{item.agent_answer}</b></p>
      )}
      {(isVoice || item.source === 'manual') && item.processing_status !== 'pendiente' && <AgentActions interactionId={item.id} />}
      {!item.company_id && !item.contact_id && (
        <div className="flex flex-wrap gap-2 pt-1">
          <Badge tone="yellow">Sin asignar</Badge>
          <Select className="min-w-0 flex-1 py-1.5 text-sm" value={companyId} onChange={(e) => setCompanyId(e.target.value)} aria-label="Asignar empresa">
            <option value="">Asignar a empresa…</option>
            {companies.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Button className="min-h-9" disabled={!companyId} loading={assign.isPending} onClick={() => assign.mutate(undefined)}>Asignar</Button>
          <ErrorMessage error={assign.error} />
        </div>
      )}
      <div className="flex items-center justify-between">
        <p className="text-xs text-muted">{item.created_by && `Por ${item.created_by}`}</p>
        <div className="flex items-center gap-1">
          <Button variant="outline" className="min-h-9" onClick={() => setEditing(true)}><Pencil className="size-4" /> Editar</Button>
          <DeleteButton iconOnly path={`/interactions/${item.id}`} label="Borrar interacción"
            confirmText="¿Borrar esta interacción? Dejará de verse en la aplicación." />
        </div>
      </div>
      {editing && <Modal title="Editar interacción" onClose={() => setEditing(false)}><InteractionForm item={item} onDone={() => setEditing(false)} /></Modal>}
    </Card>
  )
}
