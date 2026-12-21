import { Mail, MessageCircle, Pencil, Plus } from 'lucide-react'
import { useState } from 'react'
import { saveCommunicationPreference, useApiMutation, useCommunicationOptions, useCommunicationPreferences } from '@/lib/hooks'
import {
  COMMUNICATION_CHANNELS, CONSENT_SOURCES, PREFERENCE_STATUSES,
  type CommunicationChannel, type CommunicationPreference, type ConsentSource, type Contact, type PreferenceStatus,
} from '@/lib/types'
import { formatDate, todayInput } from '@/lib/utils'
import DeleteButton from './DeleteButton'
import { Badge, Button, Card, EmptyState, ErrorMessage, Field, Input, Modal, Select, Textarea } from './ui'

const CHANNEL_LABELS: Record<CommunicationChannel, string> = { whatsapp: 'WhatsApp', correo: 'Correo' }
const STATUS_TONES = { activa: 'green', pausada: 'yellow', baja: 'neutral' } as const

/** Create (no `preference`) or edit the preference of a contact for one channel. */
function PreferenceForm({ contact, preference, freeChannels, onDone }: {
  contact: Contact; preference?: CommunicationPreference; freeChannels: CommunicationChannel[]; onDone: () => void
}) {
  const options = useCommunicationOptions().data
  const [channel, setChannel] = useState<CommunicationChannel>(preference?.channel ?? freeChannels[0])
  const [status, setStatus] = useState<PreferenceStatus>(preference?.status ?? 'activa')
  const [interests, setInterests] = useState<string[]>(preference?.interests ?? [])
  const [frequency, setFrequency] = useState(preference?.frequency ?? options?.default_frequency ?? '')
  const [startsOn, setStartsOn] = useState(preference?.starts_on ?? '')
  const [consentAt, setConsentAt] = useState(preference?.consent_at ?? (preference ? '' : todayInput()))
  const [consentSource, setConsentSource] = useState<ConsentSource | ''>(preference?.consent_source ?? '')
  const [notes, setNotes] = useState(preference?.notes ?? '')
  const save = useApiMutation((data: Record<string, unknown>) => saveCommunicationPreference(contact.id, preference?.id, data))

  const toggle = (family: string) =>
    setInterests((current) => (current.includes(family) ? current.filter((f) => f !== family) : [...current, family]))

  function submit(e: React.FormEvent) {
    e.preventDefault()
    save.mutate({
      ...(preference ? {} : { channel }),
      status, interests, frequency: frequency || options?.default_frequency,
      starts_on: startsOn || null, consent_at: consentAt || null, consent_source: consentSource || null,
      notes: notes.trim() || null,
    }, { onSuccess: onDone })
  }

  const address = channel === 'whatsapp' ? contact.phone : contact.email
  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Canal">
          <Select value={channel} disabled={!!preference} onChange={(e) => setChannel(e.target.value as CommunicationChannel)}>
            {(preference ? [preference.channel] : freeChannels).map((c) => <option key={c} value={c}>{CHANNEL_LABELS[c]}</option>)}
          </Select>
        </Field>
        <Field label="Estado">
          <Select value={status} onChange={(e) => setStatus(e.target.value as PreferenceStatus)}>
            {PREFERENCE_STATUSES.map((s) => <option key={s}>{s}</option>)}
          </Select>
        </Field>
      </div>
      {!address && status === 'activa' && (
        <p className="text-sm text-danger">Este contacto no tiene {channel === 'whatsapp' ? 'teléfono' : 'correo'}: añádelo antes de activarla.</p>
      )}
      <fieldset className="flex flex-col gap-1.5 text-sm font-medium">
        <legend className="mb-1.5">Le interesa (sin marcar: todo)</legend>
        <div className="flex flex-wrap gap-3">
          {options?.families.map((f) => (
            <label key={f} className="flex items-center gap-2 font-normal">
              <input type="checkbox" className="size-5 accent-primary" checked={interests.includes(f)} onChange={() => toggle(f)} /> {f}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Frecuencia">
          <Select value={frequency} onChange={(e) => setFrequency(e.target.value)}>
            {options?.frequencies.map((f) => <option key={f}>{f}</option>)}
          </Select>
        </Field>
        <Field label="Empezar a escribirle el (vacío: ya)">
          <Input type="date" value={startsOn} onChange={(e) => setStartsOn(e.target.value)} />
        </Field>
        <Field label={`Aceptó recibirlos el${options?.require_consent ? ' *' : ''}`}>
          <Input type="date" value={consentAt} onChange={(e) => setConsentAt(e.target.value)} />
        </Field>
        <Field label={`Cómo lo aceptó${options?.require_consent ? ' *' : ''}`}>
          <Select value={consentSource} onChange={(e) => setConsentSource(e.target.value as ConsentSource | '')}>
            <option value="">—</option>
            {CONSENT_SOURCES.map((s) => <option key={s}>{s}</option>)}
          </Select>
        </Field>
      </div>
      <Field label="Notas"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
      <ErrorMessage error={save.error} />
      <Button type="submit" loading={save.isPending}>{preference ? 'Guardar cambios' : 'Añadir canal'}</Button>
      {preference && (
        <DeleteButton path={`/communication-preferences/${preference.id}`} label="Borrar (si se anotó por error)" onDone={onDone}
          confirmText="¿Borrar esta preferencia? Si el contacto ha pedido que no le escribas, mejor ponla en «baja» para que quede constancia." />
      )}
    </form>
  )
}

/** One line per channel: what they want to hear about, how often, from when and their consent. */
function PreferenceRow({ preference, onEdit }: { preference: CommunicationPreference; onEdit: () => void }) {
  const Icon = preference.channel === 'whatsapp' ? MessageCircle : Mail
  const future = preference.starts_on && preference.starts_on > todayInput()
  return (
    <li className="flex items-start justify-between gap-2">
      <div className="flex flex-1 flex-col gap-1">
        <p className="flex flex-wrap items-center gap-2">
          <Icon className="size-4" /> <span className="font-semibold">{CHANNEL_LABELS[preference.channel]}</span>
          <Badge tone={STATUS_TONES[preference.status]}>{preference.status}</Badge>
          {future && preference.status === 'activa' && <Badge tone="yellow">empieza el {formatDate(preference.starts_on!)}</Badge>}
        </p>
        <p>{preference.interests.length ? preference.interests.join(', ') : 'Todo'} · {preference.frequency}</p>
        <p className="text-xs text-muted">
          {preference.consent_at
            ? `Aceptó el ${formatDate(preference.consent_at)}${preference.consent_source ? ` (${preference.consent_source})` : ''}`
            : 'Sin consentimiento anotado'}
        </p>
        {preference.notes && <p className="whitespace-pre-wrap text-muted">{preference.notes}</p>}
      </div>
      <button aria-label="Editar preferencia" className="rounded-lg p-1.5 hover:bg-primary-soft" onClick={onEdit}><Pencil className="size-3.5" /></button>
    </li>
  )
}

/** "Comunicaciones" of a contact: through which channels, about what and from when to send them what there is. */
export default function CommunicationPreferences({ contact }: { contact: Contact }) {
  const { data, error } = useCommunicationPreferences(contact.id)
  const [dialog, setDialog] = useState<{ preference?: CommunicationPreference } | null>(null)
  const preferences = data ?? []
  const freeChannels = COMMUNICATION_CHANNELS.filter((c) => !preferences.some((p) => p.channel === c))
  return (
    <section className="mb-6">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Comunicaciones</h2>
        {freeChannels.length > 0 && <Button variant="outline" onClick={() => setDialog({})}><Plus className="size-4" /> Canal</Button>}
      </div>
      <ErrorMessage error={error} />
      <Card className="text-sm">
        {preferences.length === 0 ? <EmptyState>No recibe las novedades por ningún canal.</EmptyState> : (
          <ul className="flex flex-col gap-4">
            {preferences.map((p) => <PreferenceRow key={p.id} preference={p} onEdit={() => setDialog({ preference: p })} />)}
          </ul>
        )}
      </Card>
      {dialog && (
        <Modal title={dialog.preference ? 'Editar comunicación' : 'Nuevo canal'} onClose={() => setDialog(null)}>
          <PreferenceForm contact={contact} preference={dialog.preference} freeChannels={freeChannels} onDone={() => setDialog(null)} />
        </Modal>
      )}
    </section>
  )
}
