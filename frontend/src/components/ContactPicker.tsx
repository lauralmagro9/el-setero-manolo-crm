import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useContacts } from '@/lib/hooks'
import { fullName } from '@/lib/utils'
import ContactForm from './ContactForm'
import { Button, Field, Modal, Select } from './ui'

/** Choose the contact of a receipt to an individual, or create it on the spot. */
export default function ContactPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const contacts = useContacts({})
  const [creating, setCreating] = useState(false)
  return (
    <div className="flex flex-col gap-2">
      <Field label="Contacto (opcional)">
        <Select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Sin contacto</option>
          {contacts.data?.items.map((c) => (
            <option key={c.id} value={c.id}>{fullName(c.first_name, c.last_name)}{c.company ? ` (${c.company.name})` : ''}</option>
          ))}
        </Select>
      </Field>
      <Button type="button" variant="outline" className="min-h-9 self-start" onClick={() => setCreating(true)}>
        <Plus className="size-4" /> Nuevo contacto
      </Button>
      {creating && (
        <Modal title="Nuevo contacto" onClose={() => setCreating(false)}>
          <ContactForm onDone={(saved) => { if (saved) onChange(saved.id); setCreating(false) }} />
        </Modal>
      )}
    </div>
  )
}
