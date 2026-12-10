import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { z } from 'zod'
import { saveInteraction, useApiMutation, useCompanies, useContacts } from '@/lib/hooks'
import { DIRECTIONS, INTERACTION_TYPES } from '@/lib/types'
import { blankToNull, fullName, nowLocalInput } from '@/lib/utils'
import { Button, ErrorMessage, Field, Select, Textarea, Input } from './ui'

const schema = z.object({
  company_id: z.string(),
  contact_id: z.string(),
  occurred_at: z.string().min(1, 'Obligatorio'),
  type: z.enum(INTERACTION_TYPES),
  direction: z.string(),
  summary: z.string().trim().min(1, 'Obligatorio'),
  notes: z.string(),
}).refine((v) => v.company_id || v.contact_id, { path: ['company_id'], message: 'Elige una empresa o un contacto' })
type Values = z.infer<typeof schema>

/**
 * Register an interaction by hand, with a company, a contact or both.
 * `companyId` fixes the company (company page) and `contactId` the contact (contact page).
 */
export default function InteractionForm({ companyId, contactId, onDone }: {
  companyId?: string; contactId?: string; onDone: () => void
}) {
  const companies = useCompanies({ page_size: 100 })
  const mutation = useApiMutation((data: Record<string, unknown>) => saveInteraction(undefined, data))
  const { register, handleSubmit, control, setValue, formState: { errors } } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { company_id: companyId ?? '', contact_id: contactId ?? '', occurred_at: nowLocalInput(), type: 'Llamada', direction: '', summary: '', notes: '' },
  })
  const selected = useWatch({ control, name: 'company_id' })
  const contacts = useContacts({ company_id: selected || undefined })

  return (
    <form onSubmit={handleSubmit((v) => mutation.mutate(blankToNull(v), { onSuccess: onDone }))} className="flex flex-col gap-4">
      {/* From a contact page the company is the contact's one, filled in by the server */}
      {!contactId && (
        <Field label="Empresa" error={errors.company_id?.message}>
          <Select {...register('company_id', { onChange: () => setValue('contact_id', '') })} disabled={!!companyId}>
            <option value="">Sin empresa (elige un contacto)</option>
            {companies.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
        </Field>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {!contactId && (
          <Field label="Contacto">
            <Select {...register('contact_id')}>
              <option value="">—</option>
              {contacts.data?.items.map((c) => (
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
      <Field label="Resumen *" error={errors.summary?.message}><Textarea {...register('summary')} /></Field>
      <Field label="Notas"><Textarea {...register('notes')} /></Field>
      <p className="text-xs text-muted">El agente la leerá después para crear pedidos, tareas o datos de la empresa si hace falta; lo que escribas aquí no lo cambia.</p>
      <ErrorMessage error={mutation.error} />
      <Button type="submit" loading={mutation.isPending}>Guardar interacción</Button>
    </form>
  )
}
