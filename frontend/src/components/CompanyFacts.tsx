import { Archive, Bot, Check, Pencil, Plus, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { addFact, archiveFact, editFact, markFactsSeen, useApiMutation, useCompanyFacts } from '@/lib/hooks'
import type { CompanyFact } from '@/lib/types'
import { formatDate } from '@/lib/utils'
import { Badge, Button, Card, EmptyState, ErrorMessage, Input } from './ui'

/** Group facts by topic, keeping the order in which each topic first appears. */
function byTopic(facts: CompanyFact[]): [string, CompanyFact[]][] {
  const groups = new Map<string, CompanyFact[]>()
  for (const fact of facts) groups.set(fact.topic, [...(groups.get(fact.topic) ?? []), fact])
  return [...groups.entries()]
}

/** One fact: its text, a "nuevo" badge until seen, and edit/archive buttons. */
function FactRow({ fact, isNew }: { fact: CompanyFact; isNew: boolean }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(fact.text)
  const save = useApiMutation(() => editFact(fact.id, { text }))
  const archive = useApiMutation(() => archiveFact(fact.id))
  if (editing) {
    return (
      <li className="flex flex-wrap gap-2">
        <Input className="min-w-0 flex-1" value={text} onChange={(e) => setText(e.target.value)} aria-label="Texto del dato" />
        <Button className="min-h-9" loading={save.isPending} disabled={!text.trim()}
          onClick={() => save.mutate(undefined, { onSuccess: () => setEditing(false) })}><Check className="size-4" /></Button>
        <Button variant="ghost" className="min-h-9" onClick={() => setEditing(false)}><X className="size-4" /></Button>
        <ErrorMessage error={save.error} />
      </li>
    )
  }
  return (
    <li className="group flex items-start justify-between gap-2">
      <p className="flex-1">
        {fact.text}{' '}
        {isNew && <Badge tone="yellow">nuevo</Badge>}{' '}
        {fact.created_by_agent && <Bot className="inline size-3.5 text-muted" aria-label="Anotado por el agente" />}
      </p>
      <span className="flex shrink-0">
        <button aria-label="Editar dato" className="rounded-lg p-1.5 hover:bg-primary-soft" onClick={() => setEditing(true)}><Pencil className="size-3.5" /></button>
        <button aria-label="Archivar dato" className="rounded-lg p-1.5 hover:bg-primary-soft"
          onClick={() => confirm('¿Archivar este dato? Dejará de verse, pero queda en «Ver archivados».') && archive.mutate(undefined)}>
          <Archive className="size-3.5" />
        </button>
      </span>
    </li>
  )
}

/** Form to add a fact under an existing topic or a new one. */
function NewFactForm({ companyId, topics, onDone }: { companyId: string; topics: string[]; onDone: () => void }) {
  const [topic, setTopic] = useState('')
  const [text, setText] = useState('')
  const save = useApiMutation(() => addFact(companyId, { topic, text }))
  return (
    <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined, { onSuccess: onDone }) }}>
      <Input className="w-40" list="fact-topics" placeholder="Apartado" value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Apartado" />
      <datalist id="fact-topics">{topics.map((t) => <option key={t} value={t} />)}</datalist>
      <Input className="min-w-0 flex-1" placeholder="Qué hay que saber" value={text} onChange={(e) => setText(e.target.value)} aria-label="Dato" />
      <Button type="submit" disabled={!topic.trim() || !text.trim()} loading={save.isPending}>Añadir</Button>
      <ErrorMessage error={save.error} />
    </form>
  )
}

/** "Lo que hay que saber" of a company: facts grouped by topic, kept up to date by the notes agent and editable. */
export default function CompanyFacts({ companyId }: { companyId: string }) {
  const [showArchived, setShowArchived] = useState(false)
  const [adding, setAdding] = useState(false)
  const { data } = useCompanyFacts(companyId, showArchived)
  const seen = useApiMutation(() => markFactsSeen(companyId))
  // Facts that were new when the page opened keep their badge until the next visit
  const [newIds, setNewIds] = useState<Set<string> | null>(null)
  const facts = data?.facts ?? []
  const unseen = facts.filter((f) => !f.seen_at && !f.archived_at)

  useEffect(() => {
    if (!data || newIds) return
    setNewIds(new Set(unseen.map((f) => f.id)))
    if (unseen.length) seen.mutate(undefined)
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps

  const active = facts.filter((f) => !f.archived_at)
  const archived = facts.filter((f) => f.archived_at)
  return (
    <section className="mb-6">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Lo que hay que saber</h2>
        <Button variant="outline" onClick={() => setAdding((v) => !v)}><Plus className="size-4" /> Dato</Button>
      </div>
      <Card className="flex flex-col gap-3 text-sm">
        {active.length === 0 ? <EmptyState>Todavía no hay nada anotado.</EmptyState> : byTopic(active).map(([topic, items]) => (
          <div key={topic}>
            <h3 className="mb-1 font-semibold">{topic}</h3>
            <ul className="ml-1 flex flex-col gap-1">
              {items.map((f) => <FactRow key={f.id} fact={f} isNew={!!newIds?.has(f.id)} />)}
            </ul>
          </div>
        ))}
        {adding && <NewFactForm companyId={companyId} topics={data?.known_topics ?? []} onDone={() => setAdding(false)} />}
        <button className="self-start text-xs text-muted underline" onClick={() => setShowArchived((v) => !v)}>
          {showArchived ? 'Ocultar archivados' : 'Ver archivados'}
        </button>
        {showArchived && (archived.length === 0 ? <p className="text-xs text-muted">No hay datos archivados.</p> : (
          <ul className="flex flex-col gap-1 text-muted">
            {archived.map((f) => (
              <li key={f.id}><s>{f.topic}: {f.text}</s> · archivado el {formatDate(f.archived_at!)}</li>
            ))}
          </ul>
        ))}
      </Card>
    </section>
  )
}
