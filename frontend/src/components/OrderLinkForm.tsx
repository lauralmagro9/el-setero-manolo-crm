import { useState } from 'react'
import { saveInteraction, saveOrder, useApiMutation, useLastPrices } from '@/lib/hooks'
import { ORDER_STATUSES, type Order, type OrderStatus } from '@/lib/types'
import { CompanySelect, ContactSelect } from './CustomerSelect'
import ItemsEditor, { itemsAreComplete, type EditableItem } from './ItemsEditor'
import { Button, ErrorMessage, Field, Input, Select, Textarea } from './ui'

interface Props {
  /** The voice note the data comes from; its company and contact are kept in step with the order. */
  interactionId?: string | null
  /** Company and contact currently linked (to the order when there is one, else to the note). */
  companyId: string | null
  contactId: string | null
  order?: Order | null
  onDone: () => void
}

/** Edit what a processed note was linked to: company, contact and, if there is an order, its date, status and notes. */
export default function OrderLinkForm({ interactionId, companyId, contactId, order, onDone }: Props) {
  const [company, setCompany] = useState(companyId ?? '')
  const [contact, setContact] = useState(contactId ?? '')
  const [delivery, setDelivery] = useState(order?.requested_delivery_date ?? '')
  const [status, setStatus] = useState<OrderStatus>(order?.status ?? 'Nuevo')
  const [notes, setNotes] = useState(order?.notes ?? '')
  const [items, setItems] = useState<EditableItem[]>(
    (order?.items ?? []).map((i) => ({ id: i.id, product_id: i.product_id, quantity: String(Number(i.quantity)), unit: i.unit,
      price: i.agreed_unit_price_after_tax ? String(Number(i.agreed_unit_price_after_tax)) : '',
    })),
  )
  // A private customer (an order without company, or a note with only a contact) accepts any contact
  const individual = order ? !order.company_id : !companyId && !!contactId

  const lastPrices = useLastPrices({ company_id: company || undefined, contact_id: company ? undefined : contact || undefined, exclude_order_id: order?.id }).data

  const mutation = useApiMutation(async () => {
    const link = { ...(individual ? {} : { company_id: company }), contact_id: contact || null }
    if (order) {
      await saveOrder(order.id, {
        ...link, requested_delivery_date: delivery || null, status, notes: notes || null,
        items: items.map((i) => ({
          id: i.id, product_id: i.product_id, quantity: i.quantity, unit: i.unit || null, agreed_unit_price_after_tax: i.price || null,
        })),
      })
    }
    if (interactionId) await saveInteraction(interactionId, link)
  })

  return (
    <form
      onSubmit={(e) => { e.preventDefault(); mutation.mutate(undefined, { onSuccess: onDone }) }}
      className="flex flex-col gap-4"
    >
      {!individual && (
        <CompanySelect label="Empresa *" placeholder="Escribe para buscar…" value={company}
          onChange={(id) => { setCompany(id); setContact('') }} />
      )}
      <ContactSelect label="Contacto" placeholder="—" companyId={company || undefined} value={contact} disabled={!company && !individual} onChange={setContact} />
      {order && (
        <>
          <ItemsEditor items={items} onChange={setItems} withPrice lastPrices={lastPrices} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Fecha de entrega"><Input type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} /></Field>
            <Field label="Estado">
              <Select value={status} onChange={(e) => setStatus(e.target.value as OrderStatus)}>
                {ORDER_STATUSES.map((s) => <option key={s}>{s}</option>)}
              </Select>
            </Field>
          </div>
          <Field label="Notas"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        </>
      )}
      <ErrorMessage error={mutation.error} />
      <Button type="submit" loading={mutation.isPending} disabled={(!company && !individual) || (!!order && !itemsAreComplete(items))}>Guardar cambios</Button>
    </form>
  )
}
