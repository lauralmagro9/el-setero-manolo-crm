import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { z } from 'zod'
import { saveInteraction, useApiMutation, useCompanies, useContacts } from '@/lib/hooks'
import { DIRECTIONS, INTERACTION_TYPES, type Interaction } from '@/lib/types'
import { blankToNull, fullName, nowLocalInput } from '@/lib/utils'
import { Button, ErrorMessage, Field, Select, Textarea, Input } from './ui'

const schema = z.object({
  company_id: z.string(),
  contact_id: z.string(),
  occurred_at: z.string().min(1, 'Obligatorio'),
  type: z.enum(INTERACTION_TYPES),
  direction: z.string(),
  summary: z.string().trim(),
  notes: z.string(),
  transcript: z.string().trim(),
  is_incident: z.boolean(),
})
type Values = z.infer<typeof schema>

/** Typed by hand: always with somebody and with a summary. */
const manualSchema = schema
  .refine((v) => v.company_id || v.contact_id, { path: ['company_id'], message: 'Elige una empresa o un contacto' })
  .refine((v) => v.summary, { path: ['summary'], message: 'Obligatorio' })
/** Transcribed: it may have no customer yet, and its text is the transcript. */
const transcribedSchema = schema.refine((v) => v.transcript, { path: ['transcript'], message: 'Obligatorio' })

/**
 * Register an interaction by hand, with a company, a contact or both, or edit `item`.
 * `companyId` fixes the company (company page) and `contactId` the contact (contact page).
 */
export default function InteractionForm({ item, companyId, contactId, onDone }: {
  item?: Interaction; companyId?: string; contactId?: string; onDone: () => void
}) {
  const companies = useCompanies({ page_size: 100 })
  const mutation = useApiMutation((data: Record<string, unknown>) => saveInteraction(item?.id, data))
  const transcribed = !!item?.transcript
  const { register, handleSubmit, control, setValue, formState: { errors } } = useForm<Values>({
    resolver: zodResolver(transcribed ? transcribedSchema : manualSchema),
    defaultValues: {
      company_id: item?.company_id ?? companyId ?? '', contact_id: item?.contact_id ?? contactId ?? '',
      occurred_at: item?.occurred_at.slice(0, 16) ?? nowLocalInput(), type: item?.type ?? 'Llamada', direction: item?.direction ?? '',
      summary: item?.summary ?? '', notes: item?.notes ?? '', transcript: item?.transcript ?? '', is_incident: item?.is_incident ?? false,
    },
  })
  const selected = useWatch({ control, name: 'company_id' })
  const contacts = useContacts({ company_id: selected || undefined })
  // The customer of the edited interaction is always an option, also while the lists load or if they do not reach it
  const listed = companies.data?.items ?? []
  const companyOptions = item?.company && !listed.some((c) => c.id === item.company_id) ? [item.company, ...listed] : listed
  const people = contacts.data?.items ?? []
  const contact = item?.contact && (!selected || selected === item.company_id) ? item.contact : null
  const missingContact = contact && !people.some((c) => c.id === contact.id) ? contact : null

  /** Send the form: the transcript and the incident mark only exist when editing. */
  function submit({ transcript, is_incident, ...values }: Values) {
    const data = item ? { ...values, is_incident, ...(transcribed && { transcript }) } : values
    mutation.mutate(blankToNull(data), { onSuccess: onDone })
  }

  return (
    <form onSubmit={handleSubmit(submit)} className="flex flex-col gap-4">
      {/* From a contact page the company is the contact's one, filled in by the server */}
      {!contactId && (
        <Field label="Empresa" error={errors.company_id?.message}>
          <Select {...register('company_id', { onChange: () => setValue('contact_id', '') })} disabled={!!companyId}>
            <option value="">Sin empresa (elige un contacto)</option>
            {companyOptions.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
        </Field>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {!contactId && (
          <Field label="Contacto">
            <Select {...register('contact_id')}>
              <option value="">—</option>
              {missingContact && <option value={missingContact.id}>{fullName(missingContact.first_name, missingContact.last_name)}</option>}
              {people.map((c) => (
                <option key={c.id} value={c.id}>{fullName(c.first_name, c.last_name)}{!selected && c.company ? ` (${c.company.name})` : ''}</option>
              ))}
            </Select>
          </Field>
        )}
        <Field label="Fecha y hora *" error={errors.occurred_at?.message}><Input type="datetime-local" {...register('occurred_at')} /></Field>
        <Field label="Tipo"><Select {...register('type')}>{INTERACTION_TYPES.map((t) => <option key={t}>{t}</option>)}</Select></Field>
        <Field label="Dirección">
          <Select {...register('direction')}><option value="">—</option>{DIRECTIONS.map((d) => <option key={d}>{d}</option>)}</Select>
        </Field>
      </div>
      {transcribed && <Field label="Transcripción *" error={errors.transcript?.message}><Textarea rows={6} {...register('transcript')} /></Field>}
      <Field label={transcribed ? 'Resumen' : 'Resumen *'} error={errors.summary?.message}><Textarea {...register('summary')} /></Field>
      <Field label="Notas"><Textarea {...register('notes')} /></Field>
      {item && <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4" {...register('is_incident')} /> Es una incidencia</label>}
      <p className="text-xs text-muted">
        {item && item.processing_status !== 'pendiente'
          ? 'El agente no volverá a leerla: los pedidos, tareas o datos que ya creó no cambian.'
          : 'El agente la leerá después para crear pedidos, tareas o datos de la empresa si hace falta; lo que escribas aquí no lo cambia.'}
      </p>
      <ErrorMessage error={mutation.error} />
      <Button type="submit" loading={mutation.isPending}>{item ? 'Guardar cambios' : 'Guardar interacción'}</Button>
    </form>
  )
}
