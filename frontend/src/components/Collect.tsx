import { Wallet } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useInvoice } from '@/lib/hooks'
import type { Receivable } from '@/lib/types'
import { fullName } from '@/lib/utils'
import { PaymentsDialog } from './InvoiceDialogs'
import { Badge, Button, ErrorMessage, Modal, Spinner } from './ui'

const linkStyle = 'text-primary underline-offset-2 hover:underline'

/** Record a payment of a document of the list, which does not carry its payments. */
function CollectDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error } = useInvoice(id)
  if (data) return <PaymentsDialog invoice={data} onClose={onClose} />
  return <Modal title="Cobro" onClose={onClose}>{error ? <ErrorMessage error={error} /> : <Spinner />}</Modal>
}

/** Button to record a payment of a document still to collect. */
export function CollectButton({ row }: { row: Receivable }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" className="min-h-9" aria-label={`Cobrar ${row.invoice_number}`} onClick={() => setOpen(true)}><Wallet className="size-4" /> Cobrar</Button>
      {open && <CollectDialog id={row.id} onClose={() => setOpen(false)} />}
    </>
  )
}

/** Who owes it, with a link to their page. */
export function Debtor({ row }: { row: Receivable }) {
  if (row.company_id) return <Link to={`/crm/empresas/${row.company_id}`} className={linkStyle}>{row.customer_name}</Link>
  if (row.contact) return <Link to={`/crm/contactos/${row.contact.id}`} className={linkStyle}>{fullName(row.contact.first_name, row.contact.last_name)}</Link>
  return <>{row.customer_name ?? 'Particular'}</>
}

/** Number of a document still to collect, as a link to it. */
export function InvoiceNumber({ row }: { row: Receivable }) {
  return <Link to={`/crm/facturas/${row.id}`} className={`font-semibold ${linkStyle}`}>{row.invoice_number}</Link>
}

export function DaysOverdue({ days }: { days: number }) {
  return days > 0 ? <Badge tone="red">{days} {days === 1 ? 'día' : 'días'}</Badge> : null
}
