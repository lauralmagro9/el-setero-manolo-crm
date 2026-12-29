import { Building2, ContactRound, FileText, MessageSquare, Search, type LucideIcon } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useCompanies, useContacts, useDebounced, useInteractions, useInvoices } from '@/lib/hooks'
import { formatDate, formatMoney, fullName } from '@/lib/utils'
import { ErrorMessage, Input, Modal } from './ui'

const SHOWN = 5
const MIN_LENGTH = 2

interface Result { id: string; to: string; title: string; detail: string }

/** Search companies, contacts, invoices and notes at once; choosing a result opens it. */
function SearchDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const [text, setText] = useState('')
  const typed = text.trim()
  const search = useDebounced(typed)
  const enabled = search.length >= MIN_LENGTH
  const params = { search, page_size: SHOWN }
  const companies = useCompanies(params, enabled)
  const contacts = useContacts(params, enabled)
  const invoices = useInvoices(params, enabled)
  const notes = useInteractions(params, enabled)
  const queries = [companies, contacts, invoices, notes]
  // The results on screen may still be those of the previous text
  const ready = enabled && typed === search && queries.every((q) => !q.isFetching && !q.isPlaceholderData)

  const groups: { title: string; icon: LucideIcon; total: number; results: Result[] }[] = [
    { title: 'Empresas', icon: Building2, total: companies.data?.total ?? 0, results: companies.data?.items.map((c) => ({
      id: c.id, to: `/crm/empresas/${c.id}`, title: c.name, detail: [c.city, c.phone].filter(Boolean).join(' · '),
    })) ?? [] },
    { title: 'Contactos', icon: ContactRound, total: contacts.data?.total ?? 0, results: contacts.data?.items.map((c) => ({
      id: c.id, to: `/crm/contactos/${c.id}`, title: fullName(c.first_name, c.last_name), detail: [c.company?.name, c.phone].filter(Boolean).join(' · '),
    })) ?? [] },
    { title: 'Facturas', icon: FileText, total: invoices.data?.total ?? 0, results: invoices.data?.items.map((i) => ({
      id: i.id, to: `/crm/facturas/${i.id}`, title: i.invoice_number ?? 'Sin número',
      detail: [i.customer_name ?? (i.contact && fullName(i.contact.first_name, i.contact.last_name)), i.issue_date && formatDate(i.issue_date), i.totals && formatMoney(i.totals.total)].filter(Boolean).join(' · '),
    })) ?? [] },
    { title: 'Notas', icon: MessageSquare, total: notes.data?.total ?? 0, results: notes.data?.items.map((n) => ({
      id: n.id, to: `/crm/interacciones/${n.id}`, title: n.summary || n.notes || n.transcript || n.type,
      detail: [n.company?.name ?? (n.contact && fullName(n.contact.first_name, n.contact.last_name)), formatDate(n.occurred_at)].filter(Boolean).join(' · '),
    })) ?? [] },
  ]
  const found = enabled && typed.length >= MIN_LENGTH ? groups.filter((g) => g.results.length > 0) : []

  /** Enter opens the first result. */
  const openFirst = (e: FormEvent) => {
    e.preventDefault()
    if (!ready || !found.length) return
    onClose()
    navigate(found[0].results[0].to)
  }

  return (
    <Modal title="Buscar" onClose={onClose}>
      {/* What is typed here is not something to save: the dialog must not ask when closing */}
      <form onSubmit={openFirst} onChange={(e) => e.stopPropagation()}>
        <div className="relative mb-4">
          <Search className="absolute top-3.5 left-3 size-4 text-muted" />
          <Input autoFocus type="search" className="pl-9" aria-label="Buscar en todo el CRM" placeholder="Empresa, contacto, factura o nota…" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      </form>
      <ErrorMessage error={queries.find((q) => q.error)?.error} />
      <div aria-live="polite" className="text-sm text-muted">
        {typed.length < MIN_LENGTH ? 'Escribe al menos 2 letras.' : !ready && !queries.some((q) => q.error) ? 'Buscando…' : ready && !found.length && !queries.some((q) => q.error) ? 'Sin resultados.' : null}
      </div>
      <div className="mt-2 flex flex-col gap-4">
        {found.map(({ title, icon: Icon, total, results }) => (
          <section key={title}>
            <h3 className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase text-muted">
              <Icon className="size-4" /> {title}{total > results.length && ` · ${results.length} de ${total}`}
            </h3>
            <ul>
              {results.map((r) => (
                <li key={r.id}>
                  <Link to={r.to} onClick={onClose} className="flex min-h-11 flex-col justify-center rounded-lg px-3 py-1.5 hover:bg-primary-soft">
                    <span className="truncate font-medium">{r.title}</span>
                    {r.detail && <span className="truncate text-xs text-muted">{r.detail}</span>}
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </Modal>
  )
}

/** The general search: its dialog, also opened with Ctrl+K (Cmd+K on a Mac). */
export default function GlobalSearch({ open, setOpen }: { open: boolean; setOpen: (open: boolean) => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'k') return
      e.preventDefault()
      // Not over another dialog: opening a result would lose what is being written there
      if (!document.querySelector('[role=dialog]')) setOpen(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setOpen])
  return open ? <SearchDialog onClose={() => setOpen(false)} /> : null
}
