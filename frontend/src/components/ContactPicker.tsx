import { Plus } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import { ContactSelect } from './CustomerSelect'
import { Button, Modal, Spinner } from './ui'

// Only downloaded when a contact is created: it brings the form libraries, which most screens do not need
const ContactForm = lazy(() => import('./ContactForm'))

/** Choose the contact of a receipt to an individual, or create it on the spot. */
export default function ContactPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const [creating, setCreating] = useState(false)
  return (
    <div className="flex flex-col gap-2">
      <ContactSelect label="Contacto (opcional)" placeholder="Sin contacto" value={value} onChange={onChange} />
      <Button type="button" variant="outline" className="min-h-9 self-start" onClick={() => setCreating(true)}>
        <Plus className="size-4" /> Nuevo contacto
      </Button>
      {creating && (
        <Modal title="Nuevo contacto" onClose={() => setCreating(false)}>
          <Suspense fallback={<Spinner />}><ContactForm onDone={(saved) => { if (saved) onChange(saved.id); setCreating(false) }} /></Suspense>
        </Modal>
      )}
    </div>
  )
}
