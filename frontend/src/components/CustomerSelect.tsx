import { X } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { useCompanies, useCompany, useContact, useContacts, useDebounced } from '@/lib/hooks'
import { cn, fullName } from '@/lib/utils'
import { useMarkUnsaved } from './modalGuard'
import { Field, Input } from './ui'

interface Option { id: string; name: string }

interface SelectProps {
  label: string
  value: string
  onChange: (id: string) => void
  /** Shown while nothing is chosen, e.g. "Sin empresa". */
  placeholder?: string
  disabled?: boolean
  error?: string
}

const OPTIONS_SHOWN = 20
const SEARCH_DELAY_MS = 250

/**
 * Search-as-you-type picker. The server does the search, so it reaches every record however many there are.
 * Leaving the box without picking puts the current choice back; emptying it removes the choice.
 */
function SearchSelect({ label, value, name, onChange, placeholder, disabled, error, useOptions }: SelectProps & {
  /** Name of the chosen record. */
  name: string
  /** Hook that searches the options; it must not ask the server until `enabled`. */
  useOptions: (search: string, enabled: boolean) => { options?: Option[]; total: number; stale: boolean; error: unknown }
}) {
  const [text, setText] = useState<string | null>(null) // null: not typing, the chosen name is shown
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const list = useRef<HTMLUListElement>(null)
  const listId = useId()
  const markUnsaved = useMarkUnsaved()
  const search = useDebounced(text ?? '', SEARCH_DELAY_MS)
  const { options, total, stale, error: failed } = useOptions(search, open)

  // Inside a dialog the list may open below the visible part
  useEffect(() => { if (open) list.current?.scrollIntoView({ block: 'nearest' }) }, [open, options])

  const close = () => { setOpen(false); setText(null); setActive(0) }
  const choose = (id: string) => { if (id !== value) { onChange(id); markUnsaved() } close() }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (!open) return setOpen(true)
      const last = (options?.length ?? 1) - 1
      setActive((i) => Math.max(0, Math.min(last, i + (e.key === 'ArrowDown' ? 1 : -1))))
    } else if (e.key === 'Enter' && open) {
      e.preventDefault() // it picks an option, it does not send the form
      const option = options?.[active]
      // Never pick from the results of what was typed before
      if (option && !stale && search === (text ?? '')) choose(option.id)
    } else if (e.key === 'Escape' && open) {
      e.stopPropagation() // it closes the list, not the dialog
      close()
    }
  }

  return (
    <div className="relative" onBlur={close}>
      <Field label={label} error={error}>
        <Input
          role="combobox" aria-expanded={open} aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={open && options?.[active] ? `${listId}-${active}` : undefined}
          autoComplete="off" className="pr-10" disabled={disabled} placeholder={placeholder} value={text ?? name}
          onFocus={(e) => { e.target.select(); setOpen(true) }} onClick={() => setOpen(true)} onKeyDown={onKeyDown}
          onChange={(e) => {
            setText(e.target.value); setOpen(true); setActive(0)
            if (!e.target.value && value) onChange('')
          }}
        />
      </Field>
      {value && !disabled && (
        <button type="button" aria-label={`Quitar ${label.replace(/ \*$/, '').toLowerCase()}`}
          className="absolute top-8 right-1.5 rounded-lg p-2 hover:bg-primary-soft" onClick={() => choose('')}>
          <X className="size-4" />
        </button>
      )}
      {open && (
        <ul ref={list} id={listId} role="listbox" aria-label={label}
          className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-border bg-card text-sm shadow-lg">
          {options?.map((o, i) => (
            <li key={o.id} id={`${listId}-${i}`} role="option" aria-selected={o.id === value}
              className={cn('cursor-pointer px-3 py-2.5 hover:bg-primary-soft', i === active && 'bg-primary-soft', o.id === value && 'font-semibold')}
              onMouseDown={(e) => e.preventDefault()} // keeps the focus in the box, so it does not close before the click
              onClick={() => choose(o.id)}>
              {o.name}
            </li>
          ))}
          {failed ? <li className="px-3 py-2 text-danger">No se ha podido buscar</li>
            : !options ? <li className="px-3 py-2 text-muted">Buscando…</li>
              : options.length === 0 ? <li className="px-3 py-2 text-muted">Sin resultados</li>
                : total > options.length && <li className="px-3 py-2 text-xs text-muted">Hay {total}: escribe para encontrar el resto</li>}
        </ul>
      )}
    </div>
  )
}

/** Name to show for the chosen record while it loads or when it can no longer be read. */
const chosenName = (value: string, name: string | undefined, failed: boolean) =>
  !value ? '' : name ?? (failed ? 'No disponible' : 'Cargando…')

function useCompanyOptions(search: string, enabled: boolean) {
  const { data, error, isPlaceholderData } = useCompanies({ search, page_size: OPTIONS_SHOWN }, enabled)
  return { options: data?.items, total: data?.total ?? 0, stale: isPlaceholderData, error }
}

/** Choose a company by typing part of its name, city or tax id. */
export function CompanySelect(props: SelectProps) {
  const { data, isError } = useCompany(props.value || undefined)
  return <SearchSelect {...props} name={chosenName(props.value, data?.name, isError)} useOptions={useCompanyOptions} />
}

function ContactSearch({ companyId, ...props }: SelectProps & { companyId?: string }) {
  const { data, isError } = useContact(props.value || undefined)
  /** With a company they are all its people; without it, each one says where they belong. */
  const label = (c: NonNullable<typeof data>) =>
    fullName(c.first_name, c.last_name) + (companyId ? '' : c.company ? ` (${c.company.name})` : ' (particular)')
  function useOptions(search: string, enabled: boolean) {
    const { data: found, error, isPlaceholderData } = useContacts({ company_id: companyId, search, page_size: OPTIONS_SHOWN }, enabled)
    return { options: found?.items.map((c) => ({ id: c.id, name: label(c) })), total: found?.total ?? 0, stale: isPlaceholderData, error }
  }
  return <SearchSelect {...props} name={chosenName(props.value, data && label(data), isError)} useOptions={useOptions} />
}

/** Choose a contact, of `companyId` when it is given. The key drops the list of the previous company. */
export function ContactSelect(props: SelectProps & { companyId?: string }) {
  return <ContactSearch key={props.companyId ?? ''} {...props} />
}
