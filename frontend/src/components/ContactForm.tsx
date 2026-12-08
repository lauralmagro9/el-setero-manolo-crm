import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { saveContact, useApiMutation, useCompanies } from '@/lib/hooks'
import { CUSTOMER_STATUSES, SUPPLIER_STATUSES, type Contact } from '@/lib/types'
import { blankToNull } from '@/lib/utils'
import DeleteButton from './DeleteButton'
import { Button, ErrorMessage, Field, Input, Select, Textarea } from './ui'

const schema = z.object({
  company_id: z.string(),
  first_name: z.string().trim().min(1, 'Obligatorio'),
  last_name: z.string(), position: z.string(), phone: z.string(),
  email: z.string().refine((v) => !v || z.email().safeParse(v).success, 'Correo no válido'),
  is_primary: z.boolean(), summary: z.string(), customer_status: z.string(), supplier_status: z.string(),
  tax_id: z.string(), billing_address: z.string(),
})
type Values = z.infer<typeof schema>

/** Create or edit a contact (without company: private customer). `companyId` pre-selects (and fixes) the company. */
export default function ContactForm({ contact, companyId, onDone }: {
  contact?: Contact; companyId?: string; onDone: (saved?: Contact) => void
}) {
  const companies = useCompanies({ page_size: 100 })
  const mutation = useApiMutation((data: Partial<Contact>) => saveContact(contact?.id, data))
  const { register, handleSubmit, watch, formState: { errors } } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      company_id: contact?.company_id ?? companyId ?? '', first_name: contact?.first_name ?? '',
      last_name: contact?.last_name ?? '', position: contact?.position ?? '', phone: contact?.phone ?? '',
      email: contact?.email ?? '', is_primary: contact?.is_primary ?? false, summary: contact?.summary ?? '',
      // A company contact shows its company's status: it is not part of the contact
      customer_status: contact?.company_id ? '' : contact?.customer_status ?? '',
      supplier_status: contact?.company_id ? '' : contact?.supplier_status ?? '',
      tax_id: contact?.tax_id ?? '', billing_address: contact?.billing_address ?? '',
    },
  })
  const isPrivate = !watch('company_id')
  /** A company contact sends no status (the company keeps it) and no private fiscal data. */
  const payload = (v: Values) => (isPrivate ? v : { ...v, customer_status: '', supplier_status: '', tax_id: '', billing_address: '' })

  return (
    <form onSubmit={handleSubmit((v) => mutation.mutate(blankToNull(payload(v)) as Partial<Contact>, { onSuccess: (saved) => onDone(saved) }))} className="flex flex-col gap-4">
      <Field label="Empresa" error={errors.company_id?.message}>
        <Select {...register('company_id')} disabled={!!companyId}>
          <option value="">Sin empresa (particular)</option>
          {companies.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Nombre *" error={errors.first_name?.message}><Input {...register('first_name')} /></Field>
        <Field label="Apellidos"><Input {...register('last_name')} /></Field>
        <Field label="Cargo"><Input {...register('position')} /></Field>
        <Field label="Teléfono (WhatsApp)"><Input type="tel" placeholder="+34600000000" {...register('phone')} /></Field>
        <Field label="Correo" error={errors.email?.message}><Input type="email" {...register('email')} /></Field>
      </div>
      {isPrivate ? (
      <div className="flex flex-col gap-1.5">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Estado como cliente">
            <Select {...register('customer_status')}>
              <option value="">—</option>
              {CUSTOMER_STATUSES.map((s) => <option key={s}>{s}</option>)}
            </Select>
          </Field>
          <Field label="Estado como proveedor">
            <Select {...register('supplier_status')}>
              <option value="">—</option>
              {SUPPLIER_STATUSES.map((s) => <option key={s}>{s}</option>)}
            </Select>
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="DNI / NIE"><Input {...register('tax_id')} /></Field>
          <Field label="Dirección fiscal"><Input {...register('billing_address')} /></Field>
        </div>
      </div>
      ) : (
        <p className="text-xs text-muted">El estado comercial lo lleva la empresa: cámbialo en su ficha o en el pipeline.</p>
      )}
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" className="size-5 accent-primary" {...register('is_primary')} /> Contacto principal
      </label>
      <Field label="Notas"><Textarea {...register('summary')} /></Field>
      <ErrorMessage error={mutation.error} />
      <Button type="submit" loading={mutation.isPending}>{contact ? 'Guardar cambios' : 'Crear contacto'}</Button>
      {contact && (
        <DeleteButton path={`/contacts/${contact.id}`} label="Borrar contacto" onDone={() => onDone()}
          confirmText={`¿Borrar a ${contact.first_name}? Sus interacciones se conservan, sin contacto.`} />
      )}
    </form>
  )
}
