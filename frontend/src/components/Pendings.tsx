import { Bot, Check, FilePlus, Pencil, Plus, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '@/lib/api'
import {
  applyProposal, completeTask, createTask, discardProposal, dismissTask, updateTask, useApiMutation, useProposals, useTasks,
} from '@/lib/hooks'
import type { AgentProposal, Order, Task } from '@/lib/types'
import { endOfWeekInput, formatDate, fullName } from '@/lib/utils'
import { Badge, Button, Card, EmptyState, ErrorMessage, Field, Input, Modal, Textarea } from './ui'

const today = () => new Date().toISOString().slice(0, 10)

/** Who or what a task is about, as a link. */
function Subject({ task }: { task: Task }) {
  if (task.company) return <Link className="text-primary underline" to={`/crm/empresas/${task.company.id}`}>{task.company.name}</Link>
  if (task.contact) {
    return <Link className="text-primary underline" to={`/crm/contactos/${task.contact.id}`}>{fullName(task.contact.first_name, task.contact.last_name)}</Link>
  }
  return null
}

/** Edit the title, the description and the date of a task. */
function EditTaskForm({ task, onDone }: { task: Task; onDone: () => void }) {
  const [title, setTitle] = useState(task.title)
  const [description, setDescription] = useState(task.description ?? '')
  const [due, setDue] = useState(task.due_date ?? '')
  const save = useApiMutation(() => updateTask(task.id, { title, description: description.trim() || null, due_date: due || null }))
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined, { onSuccess: onDone }) }}>
      <Field label="Qué hay que hacer *"><Input value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Detalles"><Textarea value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <Field label="Fecha"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
      <ErrorMessage error={save.error} />
      <Button type="submit" disabled={!title.trim()} loading={save.isPending}>Guardar tarea</Button>
    </form>
  )
}

/** One open task with its shortcuts: create the invoice of its order, open the invoice, edit, done, ignore. */
function TaskRow({ task, showSubject }: { task: Task; showSubject: boolean }) {
  const navigate = useNavigate()
  const done = useApiMutation(() => completeTask(task.id))
  const ignore = useApiMutation(() => dismissTask(task.id))
  const [opening, setOpening] = useState(false)
  const [editing, setEditing] = useState(false)
  const overdue = task.due_date !== null && task.due_date < today()

  /** Open the new invoice form with the task's order already filled in. */
  async function openInvoice() {
    setOpening(true)
    try {
      const order = await api<Order>(`/orders/${task.order_id}`)
      navigate('/crm/facturas/nueva', { state: { order } })
    } finally {
      setOpening(false)
    }
  }

  return (
    <li className="flex flex-wrap items-start justify-between gap-2 border-b border-border pb-2 text-sm last:border-0 last:pb-0">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{task.title}</span>
          {task.created_by_agent && <Bot className="size-4 text-muted" aria-label="Creada por el agente" />}
          {task.due_date && <Badge tone={overdue ? 'red' : 'neutral'}>{overdue ? 'Vencida · ' : ''}{formatDate(task.due_date)}</Badge>}
        </p>
        {task.description && <p className="text-muted">{task.description}</p>}
        {showSubject && <Subject task={task} />}
        <ErrorMessage error={done.error ?? ignore.error} />
      </div>
      <div className="flex flex-wrap gap-1">
        {task.kind === 'crear_factura' && task.order_id && (
          <Button variant="outline" className="min-h-9" loading={opening} onClick={openInvoice}><FilePlus className="size-4" /> Crear factura</Button>
        )}
        {task.kind === 'registrar_cobro' && task.invoice_id && (
          <Button variant="outline" className="min-h-9" onClick={() => navigate(`/crm/facturas/${task.invoice_id}`)}>Ver factura</Button>
        )}
        <Button variant="outline" className="min-h-9" onClick={() => setEditing(true)}><Pencil className="size-4" /> Editar</Button>
        <Button variant="outline" className="min-h-9" loading={done.isPending} onClick={() => done.mutate(undefined)}>
          <Check className="size-4" /> Hecha
        </Button>
        <Button variant="ghost" className="min-h-9" loading={ignore.isPending} onClick={() => ignore.mutate(undefined)}>
          <X className="size-4" /> Ignorar
        </Button>
      </div>
      {editing && <Modal title="Editar tarea" onClose={() => setEditing(false)}><EditTaskForm task={task} onDone={() => setEditing(false)} /></Modal>}
    </li>
  )
}

/** One action proposed by the notes agent: apply it or discard it. */
function ProposalRow({ proposal }: { proposal: AgentProposal }) {
  const apply = useApiMutation(() => applyProposal(proposal.id))
  const discard = useApiMutation(() => discardProposal(proposal.id))
  return (
    <li className="flex flex-wrap items-start justify-between gap-2 border-b border-border pb-2 text-sm last:border-0 last:pb-0">
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-2 font-medium"><Bot className="size-4 text-primary" /> {proposal.description}</p>
        {proposal.reasoning && <p className="text-muted">{proposal.reasoning}</p>}
        <ErrorMessage error={apply.error ?? discard.error} />
      </div>
      <div className="flex gap-1">
        <Button className="min-h-9" loading={apply.isPending} onClick={() => apply.mutate(undefined)}><Check className="size-4" /> Aplicar</Button>
        <Button variant="ghost" className="min-h-9" loading={discard.isPending} onClick={() => discard.mutate(undefined)}>
          <X className="size-4" /> Descartar
        </Button>
      </div>
    </li>
  )
}

/** Small form to add a task to a company by hand. */
function NewTaskForm({ companyId, onDone }: { companyId: string; onDone: () => void }) {
  const [title, setTitle] = useState('')
  const [due, setDue] = useState('')
  const save = useApiMutation(() => createTask({ title, company_id: companyId, due_date: due || null }))
  return (
    <form
      className="mt-3 flex flex-wrap gap-2"
      onSubmit={(e) => { e.preventDefault(); save.mutate(undefined, { onSuccess: onDone }) }}
    >
      <Input className="min-w-0 flex-1" placeholder="Qué hay que hacer" value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Tarea" />
      <Input type="date" className="w-auto" value={due} onChange={(e) => setDue(e.target.value)} aria-label="Fecha" />
      <Button type="submit" disabled={!title.trim()} loading={save.isPending}>Añadir</Button>
      <ErrorMessage error={save.error} />
    </form>
  )
}

/** Open tasks of a company (with a form to add one), for its page. */
export function CompanyTasks({ companyId }: { companyId: string }) {
  const { data } = useTasks({ company_id: companyId })
  const [adding, setAdding] = useState(false)
  const tasks = data?.items ?? []
  return (
    <section className="mb-6">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Tareas</h2>
        <Button variant="outline" onClick={() => setAdding((v) => !v)}><Plus className="size-4" /> Tarea</Button>
      </div>
      <Card>
        {tasks.length === 0 ? <EmptyState>No hay tareas pendientes.</EmptyState> : (
          <ul className="flex flex-col gap-2">{tasks.map((t) => <TaskRow key={t.id} task={t} showSubject={false} />)}</ul>
        )}
        {adding && <NewTaskForm companyId={companyId} onDone={() => setAdding(false)} />}
      </Card>
    </section>
  )
}

/** "Pendientes" of the home panel: what the agent proposes and the open tasks up to the end of this week
 * (overdue and undated ones included). Hidden when there is nothing. */
export default function Pendings() {
  const tasks = useTasks({ due_until: endOfWeekInput() })
  const proposals = useProposals()
  const taskItems = tasks.data?.items ?? []
  const proposalItems = proposals.data ?? []
  if (taskItems.length === 0 && proposalItems.length === 0) return null
  return (
    <Card className="mb-4 flex flex-col gap-3">
      <h2 className="font-semibold">Pendientes</h2>
      {proposalItems.length > 0 && (
        <div>
          <p className="mb-2 text-xs font-semibold uppercase text-muted">El agente propone</p>
          <ul className="flex flex-col gap-2">{proposalItems.map((p) => <ProposalRow key={p.id} proposal={p} />)}</ul>
        </div>
      )}
      {taskItems.length > 0 && (
        <div>
          <p className="mb-2 text-xs font-semibold uppercase text-muted">Tareas de esta semana</p>
          <ul className="flex flex-col gap-2">{taskItems.map((t) => <TaskRow key={t.id} task={t} showSubject />)}</ul>
        </div>
      )}
    </Card>
  )
}
