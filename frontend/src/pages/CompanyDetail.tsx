import { ArrowLeft, Bot, Mail, MapPin, Pencil, Phone, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import CompanyFacts from '@/components/CompanyFacts'
import CompanyForm from '@/components/CompanyForm'
import { CompanyTasks } from '@/components/Pendings'
import DeleteButton from '@/components/DeleteButton'
import ContactForm from '@/components/ContactForm'
import InteractionForm from '@/components/InteractionForm'
import InteractionHistory from '@/components/InteractionHistory'
import InvoiceSection from '@/components/InvoiceSection'
import NewOrderForm from '@/components/NewOrderForm'
import OrderSection from '@/components/OrderSection'
import { Badge, Button, Card, EmptyState, ErrorMessage, Modal, Spinner } from '@/components/ui'
import { confirmReviewed, deleteContact, useApiMutation, useCompany } from '@/lib/hooks'
import type { Contact } from '@/lib/types'
import { formatDate, formatDateTime, fullName } from '@/lib/utils'

type Dialog = null | 'company' | 'interaction' | 'order' | { contact?: Contact }

export default function CompanyDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: company, isLoading, error } = useCompany(id)
  const [dialog, setDialog] = useState<Dialog>(null)
  const remove = useApiMutation(deleteContact)
  const review = useApiMutation(({ kind, id }: { kind: 'companies' | 'contacts'; id: string }) => confirmReviewed(kind, id))
  if (isLoading) return <Spinner />
  if (error || !company) return <ErrorMessage error={error} />
  const close = () => setDialog(null)
  // VDA receipts are issued to a person: without a main contact, only a single one is clear enough
  const mainContact = company.contacts.find((c) => c.is_primary) ?? (company.contacts.length === 1 ? company.contacts[0] : undefined)

  return (
    <>
      <Link to="/crm/empresas" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:underline"><ArrowLeft className="size-4" /> Empresas</Link>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">{company.name}</h1>
          <div className="mt-2 flex flex-wrap gap-2">
            {company.roles.map((r) => <Badge key={r}>{r}</Badge>)}
            {company.type.map((t) => <Badge key={t}>{t}</Badge>)}
            {company.customer_status && <Badge tone="green">{company.customer_status}</Badge>}
            {company.supplier_status && <Badge tone="yellow">Proveedor: {company.supplier_status}</Badge>}
            {company.pending_review && <Badge tone="red">Por revisar</Badge>}
          </div>
          {company.pending_review && (
            <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted">
              La creó el agente a partir de una nota de voz.
              <Button variant="outline" className="min-h-9" loading={review.isPending}
                onClick={() => review.mutate({ kind: 'companies', id: company.id })}>Confirmar datos</Button>
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setDialog('company')}><Pencil className="size-4" /> Editar</Button>
          <DeleteButton path={`/companies/${company.id}`} label="Borrar empresa" onDone={() => navigate('/crm/empresas')}
            confirmText={`¿Borrar «${company.name}»? También se ocultarán sus contactos, interacciones y pedidos. Si tiene facturas, no se podrá borrar.`} />
        </div>
      </div>

      {company.agent_summary && (
        <Card className="mb-4 flex flex-col gap-1 border-primary bg-primary-soft text-sm">
          <p className="flex items-center gap-2 text-xs font-semibold uppercase text-muted">
            <Bot className="size-4" /> Resumen
            {company.agent_summary_at && <span className="font-normal normal-case">· actualizado el {formatDate(company.agent_summary_at)}</span>}
          </p>
          <p className="text-base">{company.agent_summary}</p>
        </Card>
      )}

      <Card className="mb-6 flex flex-col gap-2 text-sm wrap-anywhere">
        {company.phone && <a href={`tel:${company.phone}`} className="flex items-center gap-2"><Phone className="size-4" /> {company.phone}</a>}
        {company.email && <a href={`mailto:${company.email}`} className="flex items-center gap-2"><Mail className="size-4" /> {company.email}</a>}
        {(company.address || company.city) && (
          <p className="flex items-center gap-2"><MapPin className="size-4" /> {[company.address, company.city, company.region, company.country].filter(Boolean).join(', ')}</p>
        )}
        {company.tax_id && <p className="text-muted">NIF/CIF: {company.tax_id}</p>}
        {(company.billing_name || company.billing_address) && (
          <div className="rounded-lg border border-border p-3">
            <p className="mb-1 font-semibold">Datos de facturación</p>
            <p>Nombre fiscal: <b>{company.billing_name ?? '—'}</b></p>
            <p>Dirección fiscal: <b>{company.billing_address ?? '—'}</b></p>
          </div>
        )}
        {company.description && <p className="whitespace-pre-wrap">{company.description}</p>}
        {company.status_changes.length > 0 && (
          <details className="rounded-lg border border-border p-3">
            <summary className="cursor-pointer font-semibold">Historial de estado</summary>
            <ul className="mt-2 flex flex-col gap-1">
              {company.status_changes.map((c, i) => (
                <li key={i} className="text-muted">
                  {formatDateTime(c.changed_at)} · {c.field === 'supplier_status' ? 'Proveedor: ' : ''}
                  {c.old_value ?? '—'} → <b className="text-foreground">{c.new_value ?? '—'}</b>
                  {c.created_by && ` · ${c.created_by}`}
                </li>
              ))}
            </ul>
          </details>
        )}
      </Card>

      <section className="mb-6">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Contactos</h2>
          <Button variant="outline" onClick={() => setDialog({})}><Plus className="size-4" /> Añadir</Button>
        </div>
        {company.contacts.length === 0 ? <EmptyState>Sin contactos todavía.</EmptyState> : (
          <div className="grid gap-3 sm:grid-cols-2">
            {company.contacts.map((c) => (
              <Card key={c.id} className="flex items-start justify-between gap-2">
                <div className="min-w-0 text-sm wrap-anywhere">
                  <p className="font-semibold"><Link to={`/crm/contactos/${c.id}`} className="hover:underline">{fullName(c.first_name, c.last_name)}</Link> {c.is_primary && <Badge tone="yellow">Principal</Badge>}{' '}
                    {c.pending_review && (
                      <button className="align-middle" title="Confirmar contacto" onClick={() => review.mutate({ kind: 'contacts', id: c.id })}>
                        <Badge tone="red">Por revisar ✓</Badge>
                      </button>
                    )}</p>
                  {c.position && <p className="text-muted">{c.position}</p>}
                  {c.phone && <a href={`tel:${c.phone}`} className="block">{c.phone}</a>}
                  {c.email && <a href={`mailto:${c.email}`} className="block">{c.email}</a>}
                </div>
                <div className="flex">
                  <button aria-label="Editar contacto" className="rounded-lg p-2 hover:bg-primary-soft" onClick={() => setDialog({ contact: c })}><Pencil className="size-4" /></button>
                  <button
                    aria-label="Borrar contacto" className="rounded-lg p-2 hover:bg-primary-soft"
                    onClick={() => confirm(`¿Borrar a ${c.first_name}?`) && remove.mutate(c.id)}
                  ><Trash2 className="size-4" /></button>
                </div>
              </Card>
            ))}
          </div>
        )}
        <ErrorMessage error={remove.error ?? review.error} />
      </section>

      <CompanyFacts key={`facts-${company.id}`} companyId={company.id} />
      <CompanyTasks companyId={company.id} />

      <OrderSection key={company.id} companyId={company.id} onNew={() => setDialog('order')} />
      <InvoiceSection key={`invoices-${company.id}`} companyId={company.id} contactId={mainContact?.id} />

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Historial</h2>
          <Button variant="outline" onClick={() => setDialog('interaction')}><Plus className="size-4" /> Interacción</Button>
        </div>
        <InteractionHistory key={company.id} companyId={company.id} />
      </section>

      {dialog === 'company' && <Modal title="Editar empresa" onClose={close}><CompanyForm company={company} onDone={close} /></Modal>}
      {dialog === 'order' && <Modal title="Nuevo pedido" onClose={close}><NewOrderForm initial={{ company_id: company.id }} onDone={close} /></Modal>}
      {dialog === 'interaction' && <Modal title="Nueva interacción" onClose={close}><InteractionForm companyId={company.id} onDone={close} /></Modal>}
      {dialog && typeof dialog === 'object' && (
        <Modal title={dialog.contact ? 'Editar contacto' : 'Nuevo contacto'} onClose={close}>
          <ContactForm contact={dialog.contact} companyId={company.id} onDone={close} />
        </Modal>
      )}
    </>
  )
}
