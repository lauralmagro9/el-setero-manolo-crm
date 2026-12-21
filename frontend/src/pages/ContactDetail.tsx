import { ArrowLeft, Mail, Pencil, Phone, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import CommunicationPreferences from '@/components/CommunicationPreferences'
import ContactForm from '@/components/ContactForm'
import InteractionForm from '@/components/InteractionForm'
import InteractionItem from '@/components/InteractionItem'
import OrderSection from '@/components/OrderSection'
import { Badge, Button, Card, EmptyState, ErrorMessage, Modal, Spinner } from '@/components/ui'
import { useContact, useInteractions } from '@/lib/hooks'
import { fullName } from '@/lib/utils'

/** One contact (of a company or private) with their orders and interactions. */
export default function ContactDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: contact, isLoading, error } = useContact(id)
  const [editing, setEditing] = useState(false)
  const [adding, setAdding] = useState(false)
  const interactions = useInteractions({ contact_id: id })
  if (isLoading) return <Spinner />
  if (error || !contact) return <ErrorMessage error={error} />

  return (
    <>
      <Link to="/crm/contactos" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:underline"><ArrowLeft className="size-4" /> Contactos</Link>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <h1 className="text-2xl font-bold">{fullName(contact.first_name, contact.last_name)}</h1>
        <Button variant="outline" onClick={() => setEditing(true)}><Pencil className="size-4" /> Editar</Button>
      </div>
      <Card className="mb-6 flex flex-col gap-2 text-sm">
        {contact.company
          ? <Link to={`/crm/empresas/${contact.company.id}`} className="text-primary hover:underline">{contact.company.name}</Link>
          : <p className="text-muted">Particular</p>}
        {contact.position && <p className="text-muted">{contact.position}</p>}
        {(contact.customer_status || contact.supplier_status) && (
          <div className="flex flex-wrap gap-2">
            {contact.customer_status && <Badge tone="green">{contact.customer_status}</Badge>}
            {contact.supplier_status && <Badge tone="yellow">Proveedor: {contact.supplier_status}</Badge>}
            {contact.company && <span className="text-xs text-muted">(estado de la empresa)</span>}
          </div>
        )}
        {!contact.company && (contact.tax_id || contact.billing_address) && (
          <p className="text-muted">{[contact.tax_id && `DNI/NIE: ${contact.tax_id}`, contact.billing_address].filter(Boolean).join(' · ')}</p>
        )}
        {contact.phone && <a href={`tel:${contact.phone}`} className="flex items-center gap-2"><Phone className="size-4" /> {contact.phone}</a>}
        {contact.email && <a href={`mailto:${contact.email}`} className="flex items-center gap-2"><Mail className="size-4" /> {contact.email}</a>}
        {contact.summary && <p className="whitespace-pre-wrap">{contact.summary}</p>}
      </Card>

      <CommunicationPreferences key={`com-${contact.id}`} contact={contact} />

      <OrderSection key={contact.id} contactId={contact.id} />

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Interacciones</h2>
          <Button variant="outline" onClick={() => setAdding(true)}><Plus className="size-4" /> Interacción</Button>
        </div>
        <ErrorMessage error={interactions.error} />
        {interactions.data?.items.length === 0 ? <EmptyState>Sin interacciones todavía.</EmptyState> : (
          <div className="flex flex-col gap-3">
            {interactions.data?.items.map((i) => <InteractionItem key={i.id} item={i} showCompany={false} />)}
          </div>
        )}
      </section>

      {adding && (
        <Modal title="Nueva interacción" onClose={() => setAdding(false)}>
          <InteractionForm contactId={contact.id} onDone={() => setAdding(false)} />
        </Modal>
      )}

      {editing && (
        <Modal title="Editar contacto" onClose={() => setEditing(false)}>
          {/* Without a saved contact the form deleted it: go back to the list */}
          <ContactForm contact={contact} onDone={(saved) => (saved ? setEditing(false) : navigate('/crm/contactos'))} />
        </Modal>
      )}
    </>
  )
}
