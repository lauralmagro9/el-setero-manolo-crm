import { FileText, Wallet } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useInvoices, useReceivables } from '@/lib/hooks'
import { INVOICE_STATUS_LABELS, type Invoice } from '@/lib/types'
import { formatDate, formatMoney } from '@/lib/utils'
import { STATUS_TONE } from './InvoiceBadges'
import { PaymentsDialog } from './InvoiceDialogs'
import Pagination from './Pagination'
import { Badge, Button, Card, EmptyState, ErrorMessage, Spinner } from './ui'

const PAGE_SIZE = 5

function InvoiceLine({ invoice }: { invoice: Invoice }) {
  const [collecting, setCollecting] = useState(false)
  const owed = invoice.status === 'emitida' && Number(invoice.outstanding_amount) > 0
  return (
    <Card className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
      <Link to={`/crm/facturas/${invoice.id}`} className="font-semibold text-primary underline-offset-2 hover:underline">{invoice.invoice_number}</Link>
      <span className="text-muted">{invoice.issue_date && formatDate(invoice.issue_date)}</span>
      {invoice.status !== 'emitida' && <Badge tone={STATUS_TONE[invoice.status]}>{INVOICE_STATUS_LABELS[invoice.status]}</Badge>}
      {invoice.paid && <Badge tone="green">Pagada</Badge>}
      {owed && (
        <Badge tone={invoice.balance_status === 'vencida' ? 'red' : 'yellow'}>
          {invoice.balance_status === 'vencida' ? 'Vencida' : 'Pendiente'} · {formatMoney(invoice.outstanding_amount)}
        </Badge>
      )}
      <span className="flex-1" />
      <b>{formatMoney(invoice.totals?.total ?? 0)}</b>
      {owed && <Button variant="outline" className="min-h-9" onClick={() => setCollecting(true)}><Wallet className="size-4" /> Cobrar</Button>}
      {collecting && <PaymentsDialog invoice={invoice} onClose={() => setCollecting(false)} />}
    </Card>
  )
}

/** Documents of a company (the receipts of its people included) and what it owes, for its page. */
export default function InvoiceSection({ companyId, contactId }: {
  companyId: string
  /** Contact proposed in a new invoice. */
  contactId?: string
}) {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useInvoices({ company_id: companyId, page, page_size: PAGE_SIZE })
  const debt = useReceivables(companyId).data
  return (
    <section className="mb-6">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">Facturas</h2>
        <Link to="/crm/facturas/nueva" state={{ companyId, contactId }}>
          <Button variant="outline"><FileText className="size-4" /> Nueva factura</Button>
        </Link>
      </div>
      {debt && Number(debt.total) > 0 && (
        <p className="mb-3 text-sm">
          Debe <b>{formatMoney(debt.total)}</b>
          {Number(debt.overdue_total) > 0 && <>, de los que <b className="text-danger">{formatMoney(debt.overdue_total)}</b> ya han vencido</>}.
        </p>
      )}
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data?.total === 0 ? <EmptyState>Sin facturas todavía.</EmptyState> : (
        <div className="flex flex-col gap-3">{data?.items.map((i) => <InvoiceLine key={i.id} invoice={i} />)}</div>
      )}
      <Pagination data={data} page={page} onChange={setPage} />
    </section>
  )
}
