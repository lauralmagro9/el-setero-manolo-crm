import { Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import ContactForm from '@/components/ContactForm'
import { Badge, Button, Card, EmptyState, ErrorMessage, Input, Modal, PageHeader, Spinner } from '@/components/ui'
import { useContacts, useDebounced } from '@/lib/hooks'
import type { Contact, ContactSection } from '@/lib/types'
import { fullName } from '@/lib/utils'

const SECTIONS: { key: ContactSection; title: string }[] = [
  { key: 'empresas', title: 'Contactos de empresas' },
  { key: 'particulares', title: 'Contactos de particulares' },
  { key: 'proveedores', title: 'Contactos de proveedores' },
]

/** One block of the contacts page: a table (cards on phones) with its own pages. */
function Section({ section, title, search, onEdit }: {
  section: ContactSection; title: string; search: string; onEdit: (contact: Contact) => void
}) {
  const navigate = useNavigate()
  // The page belongs to the search it was chosen in: a new search starts at the first one
  const [paging, setPaging] = useState({ search, page: 1 })
  const page = paging.search === search ? paging.page : 1
  const { data, isLoading, error } = useContacts({ section, search, page })
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  const withCompany = section !== 'particulares'
  // Each section shows only its own status: supplier for suppliers, customer for the rest
  const withSupplierStatus = section === 'proveedores'
  const stop = (e: { stopPropagation: () => void }) => e.stopPropagation()
  const name = (c: Contact) => fullName(c.first_name, c.last_name)
  const primary = (c: Contact) => c.is_primary && <Badge tone="yellow">Principal</Badge>
  const statuses = (c: Contact) => (
    <div className="flex flex-wrap gap-2">
      {!withSupplierStatus && c.customer_status && <Badge tone="green">{c.customer_status}</Badge>}
      {withSupplierStatus && c.supplier_status && <Badge tone="yellow">Proveedor: {c.supplier_status}</Badge>}
    </div>
  )

  return (
    <section className="mb-8">
      <h2 className="mb-3 text-lg font-semibold">{title}{data && <span className="font-normal text-muted"> ({data.total})</span>}</h2>
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data && data.items.length === 0 ? <EmptyState>No hay contactos.</EmptyState> : data && (
        <>
          {/* Desktop: table */}
          <div className="hidden overflow-x-auto rounded-xl border border-border bg-card md:block">
            <table className="w-full text-left text-sm">
              <thead className="bg-primary-soft text-muted">
                <tr>
                  <th className="p-3">Nombre</th>
                  {withCompany && <th className="p-3">Empresa</th>}
                  <th className="p-3">Cargo</th><th className="p-3">Teléfono</th><th className="p-3">Correo</th>
                  {!withSupplierStatus && <th className="p-3">Estado cliente</th>}
                  {withSupplierStatus && <th className="p-3">Estado proveedor</th>}
                  <th className="p-3"><span className="sr-only">Acciones</span></th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id} onClick={() => navigate(`/crm/contactos/${c.id}`)} className="cursor-pointer border-t border-border hover:bg-primary-soft">
                    <td className="p-3 font-medium">{name(c)} {primary(c)}</td>
                    {withCompany && (
                      <td className="p-3">
                        {c.company
                          ? <Link to={`/crm/empresas/${c.company.id}`} onClick={stop} className="text-primary hover:underline">{c.company.name}</Link>
                          : <span className="text-muted">Particular</span>}
                      </td>
                    )}
                    <td className="p-3">{c.position}</td>
                    <td className="p-3">{c.phone && <a href={`tel:${c.phone}`} onClick={stop}>{c.phone}</a>}</td>
                    <td className="p-3">{c.email && <a href={`mailto:${c.email}`} onClick={stop}>{c.email}</a>}</td>
                    {!withSupplierStatus && <td className="p-3">{c.customer_status && <Badge tone="green">{c.customer_status}</Badge>}</td>}
                    {withSupplierStatus && <td className="p-3">{c.supplier_status && <Badge tone="yellow">{c.supplier_status}</Badge>}</td>}
                    <td className="p-3 text-right">
                      <Button variant="outline" className="min-h-9" onClick={(e) => { stop(e); onEdit(c) }}>Editar</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {/* Phone: cards */}
          <div className="flex flex-col gap-3 md:hidden">
            {data.items.map((c) => (
              <Card key={c.id} className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 flex-col gap-1 text-sm wrap-anywhere">
                  <p className="font-semibold"><Link to={`/crm/contactos/${c.id}`} className="hover:underline">{name(c)}</Link> {primary(c)}</p>
                  {c.company && <Link to={`/crm/empresas/${c.company.id}`} className="text-primary hover:underline">{c.company.name}</Link>}
                  {c.position && <p className="text-muted">{c.position}</p>}
                  {c.phone && <a href={`tel:${c.phone}`}>{c.phone}</a>}
                  {c.email && <a href={`mailto:${c.email}`}>{c.email}</a>}
                  {statuses(c)}
                </div>
                <Button variant="outline" onClick={() => onEdit(c)}>Editar</Button>
              </Card>
            ))}
          </div>
          {pages > 1 && (
            <div className="mt-3 flex items-center justify-end gap-2 text-sm">
              <Button variant="outline" disabled={page <= 1} onClick={() => setPaging({ search, page: page - 1 })}>Anterior</Button>
              <span>{page} / {pages}</span>
              <Button variant="outline" disabled={page >= pages} onClick={() => setPaging({ search, page: page + 1 })}>Siguiente</Button>
            </div>
          )}
        </>
      )}
    </section>
  )
}

export default function ContactsPage() {
  const [search, setSearch] = useState('')
  const debounced = useDebounced(search)
  const [dialog, setDialog] = useState<null | { contact?: Contact }>(null)

  return (
    <>
      <PageHeader title="Contactos" actions={<Button onClick={() => setDialog({})}><Plus className="size-4" /> Nuevo contacto</Button>} />
      <div className="relative mb-4">
        <Search className="absolute top-3.5 left-3 size-4 text-muted" />
        <Input className="pl-9" placeholder="Buscar nombre, teléfono, correo…" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {SECTIONS.map((s) => (
        <Section key={s.key} section={s.key} title={s.title} search={debounced} onEdit={(contact) => setDialog({ contact })} />
      ))}
      {dialog && (
        <Modal title={dialog.contact ? 'Editar contacto' : 'Nuevo contacto'} onClose={() => setDialog(null)}>
          <ContactForm contact={dialog.contact} onDone={() => setDialog(null)} />
        </Modal>
      )}
    </>
  )
}
