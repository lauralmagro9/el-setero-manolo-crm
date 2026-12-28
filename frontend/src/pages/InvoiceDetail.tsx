import { ArrowLeft, Ban, Download, FilePen, FileSymlink, Wallet } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import EmailStatusSelect from '@/components/EmailStatusSelect'
import { FiscalChangedBadge, STATUS_TONE } from '@/components/InvoiceBadges'
import { ConvertDialog, PaymentsDialog, RectifyDialog, Totals, VatSelect, VoidDialog } from '@/components/InvoiceDialogs'
import PaymentCard from '@/components/PaymentCard'
import { Badge, Button, Card, EmptyState, ErrorMessage, Field, Spinner } from '@/components/ui'
import { downloadInvoicePdf, downloadTraceabilityPdf, useInvoice } from '@/lib/hooks'
import {
  INVOICE_STATUS_LABELS, type DocumentKind, type FiscalData, type HistoryLink, type Invoice, type InvoiceHistoryEntry,
  type InvoiceRef, type InvoiceStatus,
} from '@/lib/types'
import { formatDate, formatDateTime, formatMoney, fullName } from '@/lib/utils'

/** Which dialog of the document is open; `rectify` may come pre-filled with the company's current data or another VAT rate. */
type Dialog = null | 'convert' | 'void' | 'payments' | { rectify: FiscalData | undefined; vat?: string }

/** What each document is, in plain words. */
const KIND_LABELS: Record<DocumentKind, string> = {
  recibo_vda: 'Recibo VDA a particular',
  recibo_vda_empresa: 'Recibo VDA con los datos de la empresa',
  recibo_reagp: 'Recibo REAGP',
  rectificativo: 'Rectificación',
  trazabilidad_rectificativa: 'Nuevo documento de trazabilidad',
  trazabilidad_propia: 'Documento de trazabilidad',
  otro: 'Documento',
}

/** Where each document stands now, in plain words (and the badge tone). */
const STATE_LABELS: Record<InvoiceStatus, [string, 'green' | 'yellow' | 'red' | undefined]> = {
  borrador: ['Borrador', undefined],
  emitida: ['Vigente', 'green'],
  convertido: ['Trazabilidad en uso', 'green'],
  rectificada: ['Rectificado · ya no cuenta', undefined],
  sustituido: ['Sustituido · ya no cuenta', undefined],
  anulada: ['Anulado', 'red'],
}

/** Kind of a step of the history; rectifications say whether by substitution or by differences. */
function kindLabel(entry: InvoiceHistoryEntry) {
  if (entry.kind !== 'rectificativo') return KIND_LABELS[entry.kind]
  return entry.rectification_type === 'diferencias' ? 'Rectificación por diferencias' : 'Rectificación por sustitución'
}

/** How a step relates to an earlier document, as a sentence. */
function LinkSentence({ entry, link }: { entry: InvoiceHistoryEntry; link: HistoryLink }) {
  const doc = link.id ? <DocLink doc={{ id: link.id, invoice_number: link.invoice_number }} /> : <b>{link.invoice_number}</b>
  if (link.relation === 'trazabilidad') return <>Su documento de trazabilidad es {doc}</>
  if (link.relation === 'emitido_con') return <>Se emitió junto con {doc}</>
  if (link.relation === 'sustituye') return <>Sustituye a {doc}</>
  if (entry.rectification_type === 'diferencias') return <>Corrige por diferencias a {doc}</>
  return entry.kind === 'rectificativo' ? <>Rectifica por sustitución a {doc}</> : <>Rectifica a {doc}</>
}

/** The story of the sale, newest first: every related document, the one being read marked. */
function History({ entries }: { entries: InvoiceHistoryEntry[] }) {
  if (entries.length <= 1) return <EmptyState>No hay otros documentos relacionados.</EmptyState>
  return (
    <ol className="relative ml-2 flex flex-col gap-4 border-l-2 border-border pl-6">
      {entries.map((entry) => {
        const [state, tone] = STATE_LABELS[entry.status]
        return (
          <li key={entry.id ?? `trazabilidad-${entry.invoice_number}`} className="relative">
            <span className={`absolute top-4 -left-[33px] size-4 rounded-full border-2 border-card ${entry.current ? 'bg-primary' : 'bg-border'}`} />
            <div className={`flex flex-col gap-1 rounded-lg border bg-card p-3 text-sm ${entry.current ? 'border-primary' : 'border-border'}`}>
              <div className="flex flex-wrap items-center gap-2">
                {entry.issue_date && <span className="text-muted">{formatDate(entry.issue_date)}</span>}
                {entry.current || !entry.id ? <b>{entry.invoice_number}</b> : <DocLink doc={{ ...entry, id: entry.id }} />}
                <span>{kindLabel(entry)}</span>
                <Badge tone={tone}>{state}</Badge>
                {entry.current && <Badge tone="yellow">Estás aquí</Badge>}
              </div>
              {entry.links.map((link) => (
                <p key={`${link.relation}-${link.id ?? link.invoice_number}`} className="text-muted"><LinkSentence entry={entry} link={link} /></p>
              ))}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

const linkStyle = 'text-primary underline-offset-2 hover:underline'

/** Link to the page of a related document. */
function DocLink({ doc }: { doc: Pick<InvoiceRef, 'id' | 'invoice_number'> }) {
  return <Link to={`/crm/facturas/${doc.id}`} className={linkStyle}>{doc.invoice_number}</Link>
}

/** Name, NIF/CIF and address, one per line. */
function FiscalBlock({ title, data }: { title: string; data: FiscalData }) {
  return (
    <div className="rounded-lg border border-border p-3 text-sm">
      <p className="mb-1 font-semibold">{title}</p>
      <p>Nombre fiscal: <b>{data.name ?? '—'}</b></p>
      <p>NIF/CIF: <b>{data.tax_id ?? '—'}</b></p>
      <p>Dirección fiscal: <b>{data.address ?? '—'}</b></p>
    </div>
  )
}

/** The documents that replaced this one (it no longer counts): where to look now. */
function ReplacedBy({ invoice }: { invoice: Invoice }) {
  const next = [
    ['Rectificado por', invoice.rectified_by], ['Convertido en', invoice.converted_into], ['Sustituido por', invoice.replaced_by],
  ].filter((pair): pair is [string, InvoiceRef] => pair[1] !== null)
  if (next.length === 0) return null
  return (
    <p className="mb-4 rounded-lg bg-primary-soft p-3 text-sm">
      Este documento ya no cuenta. {next.map(([label, doc]) => (
        <span key={doc.id}>{label} <DocLink doc={doc} />. </span>
      ))}
    </p>
  )
}

/** One billing document: its data, lines, payments, history and actions (collect, convert, rectify, void). */
export default function InvoiceDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: invoice, isLoading, error } = useInvoice(id)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [downloadError, setDownloadError] = useState<unknown>(null)
  if (isLoading) return <Spinner />
  if (error || !invoice) return <ErrorMessage error={error} />

  const issued = invoice.status === 'emitida'
  // A rectification by differences only holds the adjustment: it is collected and rectified on its original
  const byDifferences = invoice.rectification_type === 'diferencias'
  // Only the last document of a chain of rectifications by differences is rectified or voided
  const chainEnd = invoice.chain_end
  const outstanding = Number(invoice.outstanding_amount)
  const reagp = Number(invoice.compensation_rate ?? 0) > 0
  const vat = Number(invoice.totals?.vat_rate ?? 0)
  const close = () => setDialog(null)
  const open = (doc: Invoice) => navigate(`/crm/facturas/${doc.id}`)
  const printed: FiscalData = { name: invoice.customer_name, tax_id: invoice.customer_tax_id, address: invoice.customer_address }
  const { contact } = invoice
  const customer = invoice.company_id
    ? <Link to={`/crm/empresas/${invoice.company_id}`} className={linkStyle}>{invoice.customer_name}</Link>
    : contact
      ? <Link to={`/crm/contactos/${contact.id}`} className={linkStyle}>{fullName(contact.first_name, contact.last_name)}</Link>
      : <span>Particular</span>

  return (
    <>
      <Link to="/crm/facturas" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:underline"><ArrowLeft className="size-4" /> Facturas</Link>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">{invoice.invoice_number}</h1>
          <div className="mt-2 flex flex-wrap gap-2">
            <Badge>{invoice.invoice_type}</Badge>
            {reagp && <Badge>REAGP</Badge>}
            {invoice.rectified_invoice && <Badge>{byDifferences ? 'Rectificativo por diferencias' : 'Rectificativo'}</Badge>}
            <Badge tone={STATUS_TONE[invoice.status]}>{INVOICE_STATUS_LABELS[invoice.status]}</Badge>
            {issued && !byDifferences && <Badge tone={invoice.paid ? 'green' : 'yellow'}>{invoice.paid ? 'Pagada' : 'Pendiente de pago'}</Badge>}
            {invoice.balance_status === 'vencida' && <Badge tone="red">Vencida</Badge>}
            {invoice.fiscal_data_changed && <FiscalChangedBadge />}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => downloadInvoicePdf(invoice).catch(setDownloadError)}><Download className="size-4" /> PDF</Button>
          {invoice.traceability_number && (
            <Button variant="outline" onClick={() => downloadTraceabilityPdf(invoice).catch(setDownloadError)}><Download className="size-4" /> Trazabilidad</Button>
          )}
          {((issued && !byDifferences) || invoice.payments.length > 0) && (
            <Button variant="outline" onClick={() => setDialog('payments')}><Wallet className="size-4" /> Cobros</Button>
          )}
          {invoice.convertible && (
            <Button onClick={() => setDialog('convert')}><FileSymlink className="size-4" /> Recibo REAGP</Button>
          )}
          {issued && !chainEnd && (
            <>
              <Button variant="outline" onClick={() => setDialog({ rectify: undefined })}><FilePen className="size-4" /> Rectificar</Button>
              <Button variant="ghost" onClick={() => setDialog('void')}><Ban className="size-4" /> Anular</Button>
            </>
          )}
        </div>
      </div>
      <ErrorMessage error={downloadError} />
      <ReplacedBy invoice={invoice} />
      {byDifferences && issued && invoice.rectified_invoice && (
        <p className="mb-4 rounded-lg bg-primary-soft p-3 text-sm">
          Rectificación por diferencias de <DocLink doc={invoice.rectified_invoice} />: solo recoge el ajuste y todos los
          documentos cuentan. Se cobra en el documento original
          {invoice.collected_on && <> <DocLink doc={invoice.collected_on} /></>}
          {invoice.current_total && <>, por el total con las rectificaciones: <b>{formatMoney(invoice.current_total)}</b></>}.
          {issued && (chainEnd
            ? <> Para corregir de nuevo, rectifica la última rectificación, <DocLink doc={chainEnd} />.</>
            : <> Si hay más cambios, rectifica este documento.</>)}
        </p>
      )}
      {invoice.differences.length > 0 && (
        <Card className="mb-6 flex flex-col gap-2 text-sm">
          <p>
            Rectificado por diferencias: {invoice.differences.map((d, i) => (
              <span key={d.id}>{i > 0 && ', '}<DocLink doc={d} /></span>
            ))}. Sigue vigente y se cobra el total con las rectificaciones: <b>{formatMoney(invoice.due_amount)}</b>.
            {issued && chainEnd && <> Para corregir de nuevo, rectifica la última rectificación, <DocLink doc={chainEnd} />.</>}
          </p>
          {invoice.current_items && (
            <ul className="list-disc pl-5">
              {invoice.current_items.map((line, i) => (
                <li key={i}>
                  {line.description}: {Number(line.quantity).toLocaleString('es-ES')} {line.unit} a {formatMoney(line.unit_price)}/{line.unit} (base)
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {invoice.fiscal_data_changed && invoice.current_fiscal_data && (
        <Card className="mb-6 flex flex-col gap-3 border-accent">
          <p className="text-sm">Los datos fiscales de la empresa han cambiado desde que se emitió este documento.</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <FiscalBlock title="En el documento" data={printed} />
            <FiscalBlock title="En la ficha de la empresa" data={invoice.current_fiscal_data} />
          </div>
          {chainEnd ? (
            <p className="text-sm">Para rectificarlos, abre la última rectificación, <DocLink doc={chainEnd} />.</p>
          ) : (
            <div>
              <Button onClick={() => setDialog({ rectify: invoice.current_fiscal_data ?? undefined })}>
                <FilePen className="size-4" /> Rectificar con los datos actuales
              </Button>
            </div>
          )}
        </Card>
      )}

      <Card className="mb-6 grid gap-3 text-sm sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <p>Cliente: {customer}</p>
          {invoice.issue_date && <p>Fecha de expedición: <b>{formatDate(invoice.issue_date)}</b></p>}
          {invoice.operation_date && <p>Fecha de operación: <b>{formatDate(invoice.operation_date)}</b></p>}
          {invoice.due_date && <p>Vence: <b>{formatDate(invoice.due_date)}</b></p>}
          {invoice.traceability_number && <p>Documento de trazabilidad: <b>{invoice.traceability_number}</b></p>}
          {invoice.email_sent_at && <p className="text-muted">Enviada el {formatDateTime(invoice.email_sent_at)}</p>}
          {invoice.created_by && <p className="text-muted">Emitida por {invoice.created_by}</p>}
        </div>
        {invoice.company_id && <FiscalBlock title="Datos fiscales del documento" data={printed} />}
      </Card>

      {invoice.status !== 'borrador' && (
        <Card className="mb-6 flex flex-wrap items-center gap-3 text-sm">
          <h2 className="mr-2 text-lg font-semibold">Envío</h2>
          <EmailStatusSelect invoice={invoice} />
        </Card>
      )}

      {issued && !byDifferences && <PaymentCard invoice={invoice} />}

      {vat > 0 && issued && !chainEnd && (
        <Card className="mb-6 flex flex-wrap items-end gap-3 text-sm">
          <Field label="IVA aplicado" className="w-52">
            {/* Never changed in place: another rate opens the rectification that applies it */}
            <VatSelect value={String(vat)} current={String(vat)} onChange={(rate) => setDialog({ rectify: undefined, vat: rate })} />
          </Field>
          <p className="pb-3 text-muted">Ya está emitida: si eliges otro IVA se prepara una factura rectificativa que la sustituye.</p>
        </Card>
      )}

      <section className="mb-6">
        <h2 className="mb-3 text-lg font-semibold">Líneas</h2>
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-left text-sm">
            <thead className="bg-primary-soft text-muted">
              <tr><th className="p-3">Producto</th><th className="p-3">Especie</th><th className="p-3">Descripción</th><th className="p-3 text-right">Cantidad</th><th className="p-3 text-right">Precio base</th><th className="p-3 text-right">Importe</th></tr>
            </thead>
            <tbody>
              {invoice.items.map((line, i) => (
                <tr key={line.id} className="border-t border-border">
                  <td className="p-3">{line.product_name}</td>
                  <td className="p-3 italic">{line.species}</td>
                  <td className="p-3">{line.description}</td>
                  <td className="p-3 text-right">{Number(line.quantity).toLocaleString('es-ES')} {line.unit}</td>
                  <td className="p-3 text-right">{formatMoney(line.unit_price)}/{line.unit}</td>
                  <td className="p-3 text-right">{invoice.totals ? formatMoney(invoice.totals.line_amounts[i]) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-3 sm:ml-auto sm:max-w-sm"><Totals totals={invoice.totals ?? undefined} /></div>
        {((issued && !byDifferences) || invoice.payments.length > 0) && (
          <p className="mt-2 text-right text-sm">
            Cobrado {formatMoney(invoice.paid_amount)} · {outstanding < 0
              ? <>A devolver <b>{formatMoney(-outstanding)}</b></>
              : <>Pendiente <b>{formatMoney(invoice.outstanding_amount)}</b></>}
          </p>
        )}
      </section>

      {(invoice.notes || invoice.void_reason || invoice.rectification_reason) && (
        <Card className="mb-6 flex flex-col gap-2 text-sm">
          {invoice.rectified_invoice && (
            <p>
              {byDifferences ? 'Rectifica por diferencias a' : 'Rectifica a'}{' '}
              {(invoice.replaced_documents.length > 0 ? invoice.replaced_documents : [invoice.rectified_invoice]).map((doc, i, all) => (
                <span key={doc.id}>{i > 0 && (i === all.length - 1 ? ' y ' : ', ')}<DocLink doc={doc} /></span>
              ))}.
              Motivo: {invoice.rectification_reason}
            </p>
          )}
          {invoice.void_reason && <p className="text-danger">Anulado{invoice.voided_at && ` el ${formatDateTime(invoice.voided_at)}`}: {invoice.void_reason}</p>}
          {invoice.notes && (<><p className="font-semibold">Observaciones</p><p className="whitespace-pre-wrap">{invoice.notes}</p></>)}
        </Card>
      )}

      <section className="mb-6">
        <h2 className="mb-3 text-lg font-semibold">Historial</h2>
        <History entries={invoice.history} />
      </section>

      {dialog === 'payments' && <PaymentsDialog invoice={invoice} onClose={close} />}
      {dialog === 'void' && <VoidDialog invoice={invoice} onClose={close} />}
      {dialog === 'convert' && <ConvertDialog invoice={invoice} onClose={close} onDone={open} />}
      {dialog !== null && typeof dialog === 'object' && (
        <RectifyDialog invoice={invoice} fiscal={dialog.rectify} vat={dialog.vat} onClose={close} onDone={open} />
      )}
    </>
  )
}
