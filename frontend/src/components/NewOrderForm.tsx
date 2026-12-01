import { useState } from 'react'
import { createOrder, useApiMutation, useCompanies, useContacts } from '@/lib/hooks'
import { cn, fullName } from '@/lib/utils'
import ContactPicker from './ContactPicker'
import ItemsEditor, { itemsAreComplete, type EditableItem } from './ItemsEditor'
import { Button, ErrorMessage, Field, Input, Select, Textarea } from './ui'

/** Take a new order by hand, for a company or a private customer. */
export default function NewOrderForm({ onDone }: { onDone: () => void }) {
  const [individual, setIndividual] = useState(false)
  const [company, setCompany] = useState('')
  const [contact, setContact] = useState('')
  const [delivery, setDelivery] = useState('')
  const [notes, setNotes] = useState('')
  const [items, setItems] = useState<EditableItem[]>([{ product_id: '', quantity: '', unit: 'kg' }])
  const companies = useCompanies({ page_size: 100 })
  const contacts = useContacts({ company_id: company || undefined })

  const mutation = useApiMutation(() => createOrder({
    company_id: individual ? null : company, contact_id: contact || null,
    requested_delivery_date: delivery || null, notes: notes || null,
    items: items.map((i) => ({
      product_id: i.product_id, quantity: i.quantity, unit: i.unit || null, agreed_unit_price_after_tax: i.price || null,
    })),
  }))

  /** Changing the kind of customer empties the choice made for the other one. */
  const chooseKind = (next: boolean) => { setIndividual(next); setCompany(''); setContact('') }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex gap-2">
        {[false, true].map((kind) => (
          <button type="button" key={String(kind)} aria-pressed={individual === kind} onClick={() => chooseKind(kind)}
            className={cn('min-h-11 flex-1 rounded-lg border px-3 text-sm font-medium',
              individual === kind ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-card')}>
            {kind ? 'Particular' : 'Empresa'}
          </button>
        ))}
      </div>
      {/* Outside the form below: the contact picker opens a form of its own */}
      {individual ? <ContactPicker value={contact} onChange={setContact} /> : (
        <>
          <Field label="Empresa *">
            <Select value={company} onChange={(e) => { setCompany(e.target.value); setContact('') }}>
              <option value="">Elige una empresa…</option>
              {companies.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          </Field>
          <Field label="Contacto">
            <Select value={contact} onChange={(e) => setContact(e.target.value)}>
              <option value="">—</option>
              {company && contacts.data?.items.map((c) => <option key={c.id} value={c.id}>{fullName(c.first_name, c.last_name)}</option>)}
            </Select>
          </Field>
        </>
      )}
      <form onSubmit={(e) => { e.preventDefault(); mutation.mutate(undefined, { onSuccess: onDone }) }} className="flex flex-col gap-4">
        <ItemsEditor items={items} onChange={setItems} withPrice />
        <Field label="Fecha de entrega"><Input type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} /></Field>
        <Field label="Notas"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        <ErrorMessage error={mutation.error} />
        <Button type="submit" loading={mutation.isPending} disabled={(!individual && !company) || !itemsAreComplete(items)}>Crear pedido</Button>
      </form>
    </div>
  )
}
