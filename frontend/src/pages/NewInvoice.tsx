import { zodResolver } from '@hookform/resolvers/zod'
import { CheckCircle2, Download, Pencil, Plus, Search, Trash2, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { useFieldArray, useForm, useWatch, type UseFormReturn } from 'react-hook-form'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { z } from 'zod'
import CompanyFields, { companyDefaults, companyShape, type CompanyValues } from '@/components/CompanyFields'
import CompanyForm from '@/components/CompanyForm'
import ContactPicker from '@/components/ContactPicker'
import { Button, Card, ErrorMessage, Field, Input, Modal, PageHeader, Select, Spinner, Textarea } from '@/components/ui'
import {
  createDeliveryNote, createInvoice, downloadDeliveryNotePdf, downloadInvoicePdf, downloadTraceabilityPdf, previewInvoice, resendInvoice, useApiMutation,
  useCompanies, useCompany, useDebounced, useInvoiceConfig, useInvoiceTotals, useProducts,
} from '@/lib/hooks'
import {
  BUYER_TYPES, INVOICE_TYPES, type BuyerType, type Company, type DeliveryNote, type DeliveryNotePayload, type Invoice, type InvoicePayload, type InvoiceTotals,
  type InvoiceType, type NewCompanyPayload, type Order, type Product,
} from '@/lib/types'
import { blankToNull, cn, formatDate, productLabel, todayInput } from '@/lib/utils'

const num = (v: string) => Number(v.replace(',', '.'))
const positive = (v: string) => v.trim() !== '' && num(v) > 0
const nonNegative = (v: string) => v.trim() !== '' && num(v) >= 0
const eur = (v: number | string) => new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR' }).format(Number(v))

// The company rules (name, role, type, billing data) only apply when a new company is created
const newCompanySchema = z.object(companyShape(true))

const schema = z.object({
  ...companyShape(false),
  mode: z.enum(['existing', 'new']),
  company_id: z.string(),
  contact_id: z.string(),
  invoice_type: z.enum(INVOICE_TYPES),
  buyer_type: z.enum(BUYER_TYPES),
  reagp: z.boolean(),
  traceability: z.boolean(),
  issue_date: z.string().min(1, 'Obligatorio'),
  operation_date: z.string().min(1, 'Obligatorio'),
  notes: z.string(),
  lines: z.array(z.object({
    order_item_id: z.string().optional(),
    product_id: z.string().min(1, 'Elige un producto'),
    description: z.string().trim().min(1, 'Obligatorio'),
    unit: z.string().trim().min(1, 'Obligatorio'),
    quantity: z.string().refine(positive, 'Mayor que 0'),
    unit_price: z.string().refine(nonNegative, 'Precio no válido'),
  })).min(1),
}).superRefine((v, ctx) => {
  if (v.buyer_type === 'particular') return // a ticket has no customer
  if (v.mode === 'existing' && !v.company_id) ctx.addIssue({ code: 'custom', path: ['company_id'], message: 'Elige un cliente' })
  if (v.mode === 'new') {
    const result = newCompanySchema.safeParse(v)
    if (!result.success) result.error.issues.forEach((i) => ctx.addIssue({ code: 'custom', path: i.path, message: i.message }))
  }
})
type Values = z.infer<typeof schema>

const emptyLine = { product_id: '', description: '', unit: 'kg', quantity: '1', unit_price: '' }
const COMPANY_KEYS = Object.keys(companyShape(false)) as (keyof CompanyValues)[]
const hasBilling = (c: Company) => !!(c.billing_name && c.billing_address && c.tax_id)
const pct = (rate: number | string) => `${Math.round(Number(rate) * 10000) / 100}%`
/** Name of a kind of receipt, as shown on the second screen and in the review. */
const receiptLabel = (reagp: boolean, buyer: BuyerType, traceability: boolean, type: InvoiceType = 'VDA') => (type === 'Trufa'
  ? 'Factura Trufa'
  : reagp
    ? `Recibo REAGP ${traceability ? 'con' : 'sin'} trazabilidad`
    : `Recibo VDA${buyer === 'empresa' ? ' · Empresa' : ''}`)
/** Kinds offered on the first screen: the VDA receipts, and the truffle invoice when its series is enabled. */
type Kind = 'vda' | 'reagp' | 'trufa'
const KIND_LABELS: Record<Kind, string> = { vda: 'Recibo VDA', reagp: 'Recibo REAGP', trufa: 'Factura Trufa' }
const choice = (selected: boolean) => cn('min-h-11 flex-1 rounded-lg border px-3 text-sm font-medium',
  selected ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-card')

/** Base, VAT, REAGP compensation, IRPF withholding and total: only the lines that apply (`noVat`: only the base). */
function TotalsBreakdown({ totals, emphasis, noVat }: { totals?: InvoiceTotals | null; emphasis?: boolean; noVat?: boolean }) {
  const show = (v?: string) => (totals ? eur(v ?? 0) : '—')
  if (noVat) {
    return <p className={cn('flex justify-between', emphasis && 'text-base font-bold')}><span>Total (sin IVA)</span><b>{show(totals?.taxable_base)}</b></p>
  }
  const withVat = Number(totals?.vat_rate ?? 0) > 0
  const reagp = Number(totals?.compensation_rate ?? 0) > 0
  const detailed = withVat || reagp
  return (
    <>
      {detailed && <p className="flex justify-between"><span>{withVat ? 'Total sin IVA (base imponible)' : 'Base imponible'}</span><b>{show(totals?.taxable_base)}</b></p>}
      {withVat && <p className="flex justify-between"><span>IVA ({pct(totals!.vat_rate)})</span><b>{show(totals?.vat_amount)}</b></p>}
      {reagp && <>
        <p className="flex justify-between"><span>Compensación REAGP ({pct(totals!.compensation_rate)})</span><b>{show(totals?.compensation_amount)}</b></p>
        <p className="flex justify-between"><span>Retención IRPF ({pct(totals!.withholding_rate)})</span><b>− {show(totals?.withholding_amount)}</b></p>
      </>}
      <p className={cn('flex justify-between', emphasis && 'text-base font-bold', detailed && 'mt-1 border-t border-border pt-1')}>
        <span>{reagp ? 'Total recibo' : withVat ? 'Total con IVA' : 'Total'}</span><b>{show(totals?.total)}</b>
      </p>
    </>
  )
}

/** The description proposed for a line: the one of the product, else its name. */
const printedDescription = (p: Product) => p.description?.trim() || p.name

/** The price typed in a line: the final one (what the customer pays) on a REAGP receipt, else the base one. */
const linePrice = (reagp: boolean, price: string) => (reagp
  ? { unit_price: null, final_unit_price: price }
  : { unit_price: price, final_unit_price: null })

function toPayload(v: Values): InvoicePayload {
  const company = Object.fromEntries(COMPANY_KEYS.map((k) => [k, v[k]])) as CompanyValues
  return {
    invoice_type: v.invoice_type,
    buyer_type: v.buyer_type,
    reagp: v.reagp,
    traceability: v.reagp && v.traceability,
    issue_date: v.issue_date,
    operation_date: v.operation_date,
    company_id: v.buyer_type === 'empresa' && v.mode === 'existing' ? v.company_id : null,
    new_company: v.buyer_type === 'empresa' && v.mode === 'new' ? (blankToNull(company) as unknown as NewCompanyPayload) : null,
    contact_id: v.buyer_type === 'particular' ? v.contact_id || null : null,
    notes: v.notes || null,
    lines: v.lines.map((l) => ({
      order_item_id: l.order_item_id || null, product_id: l.product_id, description: l.description, unit: l.unit,
      quantity: String(num(l.quantity)), ...linePrice(v.reagp, String(num(l.unit_price))),
    })),
  }
}

/** A delivery note with the same customer, date, notes and lines (prices without VAT) as the form. */
const toDeliveryPayload = (p: InvoicePayload): DeliveryNotePayload => ({
  invoice_type: p.invoice_type, delivery_date: p.issue_date, company_id: p.company_id, new_company: p.new_company,
  order_id: p.order_id, notes: p.notes,
  lines: p.lines.map((l) => ({ order_item_id: l.order_item_id, product_id: l.product_id, description: l.description, unit: l.unit, quantity: l.quantity, unit_price: l.unit_price ?? '0' })),
})

/** Result of saving a delivery note: customer, date, total and the PDF. */
function DeliveredResult({ note, onNew }: { note: DeliveryNote; onNew: () => void }) {
  const [downloadError, setDownloadError] = useState<unknown>(null)
  return (
    <Card className="mx-auto flex max-w-xl flex-col gap-4">
      <div className="flex items-center gap-3">
        <CheckCircle2 className="size-8 text-primary" />
        <div>
          <p className="text-xl font-bold">Hoja de entrega del {formatDate(note.delivery_date)}</p>
          <p className="text-sm text-muted">{note.customer_name} · {eur(note.total)} sin IVA</p>
        </div>
      </div>
      <p className="text-sm text-muted">Queda pendiente de facturar: desde «Hojas de entrega» se juntan las de la empresa en una factura.</p>
      <ErrorMessage error={downloadError} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => downloadDeliveryNotePdf(note).catch(setDownloadError)}><Download className="size-4" /> Descargar PDF</Button>
        <Button variant="outline" onClick={onNew}>Nuevo documento</Button>
        <Link to="/crm/facturas/hojas-entrega"><Button variant="ghost">Ver hojas de entrega</Button></Link>
      </div>
    </Card>
  )
}

/** Result of issuing an invoice: number, email status and the PDF. */
function Result({ invoice, onNew }: { invoice: Invoice; onNew: () => void }) {
  const [current, setCurrent] = useState(invoice)
  const resend = useApiMutation(() => resendInvoice(current.id))
  // Stays disabled until the server confirms that emailing is enabled
  const emailEnabled = useInvoiceConfig().data?.email_enabled ?? false
  const [downloadError, setDownloadError] = useState<unknown>(null)
  return (
    <Card className="mx-auto flex max-w-xl flex-col gap-4">
      <div className="flex items-center gap-3">
        <CheckCircle2 className="size-8 text-primary" />
        <div>
          <p className="text-xl font-bold">Factura {current.invoice_number}</p>
          {current.traceability_number && <p className="text-sm">Documento de trazabilidad {current.traceability_number}</p>}
          <p className="text-sm text-muted">{current.customer_name ?? 'Particular'} · {eur(current.totals?.total ?? 0)}</p>
        </div>
      </div>
      {current.email_status === 'sent' && <p className="text-sm">Enviada por correo a {current.email_recipient}.</p>}
      {current.email_status === 'pending' && <p className="text-sm text-muted">El envío por correo está desactivado: la factura queda pendiente de envío.</p>}
      {current.email_status === 'failed' && (
        <p className="flex gap-2 rounded-lg border border-danger p-3 text-sm text-danger">
          <TriangleAlert className="size-5 shrink-0" /> La factura se ha guardado, pero el correo falló: {current.email_error}
        </p>
      )}
      <ErrorMessage error={resend.error ?? downloadError} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => downloadInvoicePdf(current).catch(setDownloadError)}><Download className="size-4" /> Descargar PDF</Button>
        {current.traceability_number && (
          <Button onClick={() => downloadTraceabilityPdf(current).catch(setDownloadError)}><Download className="size-4" /> Trazabilidad</Button>
        )}
        {current.email_status !== 'sent' && (
          <Button variant="outline" loading={resend.isPending} disabled={!emailEnabled}
            title={emailEnabled ? undefined : 'El envío por correo está desactivado'}
            onClick={() => resend.mutate(undefined, { onSuccess: setCurrent })}>Enviar por correo</Button>
        )}
        <Button variant="outline" onClick={onNew}>Nueva factura</Button>
        <Link to="/crm/facturas"><Button variant="ghost">Ver facturas</Button></Link>
      </div>
    </Card>
  )
}

export default function NewInvoicePage() {
  const config = useInvoiceConfig()
  const products = useProducts()
  const [search, setSearch] = useState('')
  const [reviewing, setReviewing] = useState<InvoicePayload | null>(null)
  const [reviewTotals, setReviewTotals] = useState<InvoiceTotals | null>(null)
  const [issued, setIssued] = useState<Invoice | null>(null)
  const [delivered, setDelivered] = useState<DeliveryNote | null>(null)
  // A delivery note instead of an invoice: no number and no VAT (truffle series)
  const [deliveryNote, setDeliveryNote] = useState(false)
  // Set when coming from the "Crear factura" button of an order: its customer and lines are filled in
  // or from the page of a company: only its customer is
  const start = useLocation().state as { order?: Order; companyId?: string; contactId?: string } | null
  const order = start?.order
  const startCompany = order ? order.company_id ?? undefined : start?.companyId
  const navigate = useNavigate()
  const orderCompany = useCompany(startCompany)
  const [selected, setPicked] = useState<Company | null>(null)
  const [editingBilling, setEditingBilling] = useState(false)
  // First screen: choose the receipt (`kind`, then its option); second screen (`chosen`): its data
  const [kind, setKind] = useState<Kind | null>(null)
  const [chosen, setChosen] = useState(false)
  const issue = useApiMutation((data: InvoicePayload) => createInvoice(data))
  const deliver = useApiMutation((data: InvoicePayload) => createDeliveryNote(toDeliveryPayload(data)))

  const defaults = (from?: Order, customer?: { companyId?: string; contactId?: string } | null): Values => ({
    ...companyDefaults(), customer_status: 'Cliente', mode: 'existing', company_id: from?.company_id ?? customer?.companyId ?? '',
    contact_id: from?.contact_id ?? customer?.contactId ?? '', invoice_type: 'VDA', buyer_type: 'empresa', reagp: false, traceability: true,
    issue_date: todayInput(), operation_date: todayInput(), notes: '',
    lines: from?.items.length
      ? from.items.map((i) => ({ order_item_id: i.id, product_id: i.product_id, description: i.product_description || i.product_name, unit: i.unit, quantity: String(Number(i.quantity)), unit_price: '' }))
      : [{ ...emptyLine }],
  })
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: defaults(order, order ? null : start) })
  const { register, control, handleSubmit, setValue, reset, formState: { errors } } = form
  const { fields, append, remove } = useFieldArray({ control, name: 'lines' })
  const [mode, invoiceType, buyerType, lines] = useWatch({ control, name: ['mode', 'invoice_type', 'buyer_type', 'lines'] })
  const picked = selected ?? (mode === 'existing' ? orderCompany.data ?? null : null)
  const [reagp, traceability] = useWatch({ control, name: ['reagp', 'traceability'] })
  const contactId = useWatch({ control, name: 'contact_id' })
  const needsCompany = buyerType === 'empresa'
  const companies = useCompanies({ search: useDebounced(search), page_size: 6 })

  // Live amounts from the server, for the lines that already have a valid quantity and price
  const valid = lines.map((l, index) => ({ index, quantity: String(num(l.quantity || '')), unit_price: String(num(l.unit_price || '')) }))
    .filter((l) => positive(lines[l.index].quantity) && nonNegative(lines[l.index].unit_price))
  const live = useInvoiceTotals(valid.map(({ quantity, unit_price }) => ({ quantity, ...linePrice(reagp, unit_price) })), invoiceType, reagp)
  // A REAGP receipt asks for the final price: the base is that price without the compensation and the withholding
  const reagpFactor = (1 + Number(config.data?.compensation_rate ?? 0)) * (1 - Number(config.data?.withholding_rate ?? 0))
  // Series without VAT (e.g. VDA receipts) hide every VAT reference
  const rate = Number(config.data?.vat_rates?.[invoiceType] ?? config.data?.vat_rate ?? 0.1)
  const withVat = rate > 0
  const lineAmount = (i: number) => {
    const at = valid.findIndex((l) => l.index === i)
    return at >= 0 && live.data?.line_amounts[at] !== undefined ? eur(live.data.line_amounts[at]) : '—'
  }
  const liveTotals = valid.length > 0 ? live.data : undefined

  const productOf = (id: string) => products.data?.find((p) => p.id === id)

  /** Order line behind an invoice line, when it has an agreed price (which cannot be changed here). */
  const agreedLine = (i: number) => order?.items.find((x) => x.id === lines[i]?.order_item_id && x.agreed_unit_price_after_tax)

  function chooseMode(next: 'existing' | 'new') {
    setValue('mode', next)
    if (next === 'new') { setPicked(null); setValue('company_id', '') }
    else if (startCompany && !form.getValues('company_id')) setValue('company_id', startCompany)
  }

  function pick(c: Company) {
    setPicked(c)
    setValue('company_id', c.id, { shouldValidate: true })
  }

  /** Keep the chosen kind of receipt and go to its data screen. */
  function choose(next: { reagp: boolean; buyer: BuyerType; traceability?: boolean; type?: InvoiceType; delivery?: boolean }) {
    const type = next.type ?? 'VDA'
    setDeliveryNote(next.delivery ?? false)
    const nextRate = Number(config.data?.vat_rates?.[type] ?? config.data?.vat_rate ?? 0.1)
    setValue('invoice_type', type)
    setValue('reagp', next.reagp)
    setValue('buyer_type', next.buyer)
    setValue('traceability', next.traceability ?? false)
    // The order keeps what the customer pays. A REAGP receipt asks for exactly that; the others, the price without
    // VAT. Truffle orders are agreed without VAT: their price is used as it is and the VAT is added on top
    const asAgreed = next.reagp || (config.data?.base_price_types.includes(type) ?? false)
    order?.items.forEach((item, i) => {
      if (item.agreed_unit_price_after_tax && form.getValues(`lines.${i}.order_item_id`) === item.id) {
        const agreed = Number(item.agreed_unit_price_after_tax)
        setValue(`lines.${i}.unit_price`, String(Math.round((asAgreed ? agreed : agreed / (1 + nextRate)) * 10000) / 10000))
      }
    })
    setChosen(true)
  }

  async function review(v: Values) {
    const payload = { ...toPayload(v), order_id: order?.id ?? null }
    setReviewTotals(null)
    setReviewing(payload)
    setReviewTotals(await previewInvoice(payload.lines, payload.invoice_type, payload.reagp).catch(() => null))
  }

  const startOver = () => {
    navigate('/crm/facturas/nueva', { replace: true }); reset(defaults()); setPicked(null); setIssued(null); setDelivered(null); setKind(null); setChosen(false)
  }
  if (issued) {
    return (
      <>
        <PageHeader title="Factura emitida" />
        <Result invoice={issued} onNew={startOver} />
      </>
    )
  }
  if (delivered) {
    return (
      <>
        <PageHeader title="Hoja de entrega guardada" />
        <DeliveredResult note={delivered} onNew={startOver} />
      </>
    )
  }

  // Name and billing data that will be printed, for the review step
  const billing = mode === 'existing' && picked
    ? { name: picked.billing_name, taxId: picked.tax_id, address: picked.billing_address }
    : { name: reviewing?.new_company?.billing_name, taxId: reviewing?.new_company?.tax_id, address: reviewing?.new_company?.billing_address }
  const pending = needsCompany && picked && !hasBilling(picked)

  // An order fixes the customer: a company, or an individual
  const orderBanner = order && (
    <p className="mb-4 rounded-lg bg-primary-soft p-3 text-sm">
      {chosen && deliveryNote ? 'Hoja de entrega' : 'Documento'} del pedido de <b>{order.company?.name ?? 'un particular'}</b> del {formatDate(order.requested_at.slice(0, 10))}.
    </p>
  )

  if (!chosen) {
    // A VDA receipt is always a ticket to an individual: the buyer's data is added when it becomes REAGP
    const options = [
      { label: 'Con trazabilidad', hint: 'Recibo y documento de trazabilidad', pick: () => choose({ reagp: true, buyer: 'empresa', traceability: true }) },
      { label: 'Sin trazabilidad', hint: 'Solo el recibo', pick: () => choose({ reagp: true, buyer: 'empresa' }) },
    ]
    const truffle = config.data?.enabled_types.includes('Trufa') ?? false
    const kinds: Kind[] = order && !order.company_id ? ['vda'] : ['vda', 'reagp', ...(truffle ? ['trufa' as const] : [])]
    const truffleNotes = config.data?.delivery_note_types.includes('Trufa') ?? false
    const pickKind = (k: Kind) => {
      if (k === 'vda') choose({ reagp: false, buyer: 'particular' })
      else if (k === 'trufa' && !truffleNotes) choose({ reagp: false, buyer: 'empresa', type: 'Trufa' })
      else setKind(k)
    }
    const truffleOptions = [
      { label: 'Hoja de entrega', hint: 'Sin número y sin IVA. Se factura después, junto con otras de la empresa', pick: () => choose({ reagp: false, buyer: 'empresa', type: 'Trufa', delivery: true }) },
      { label: 'Factura', hint: `Factura L con IVA del ${pct(config.data?.vat_rates?.Trufa ?? 0)}`, pick: () => choose({ reagp: false, buyer: 'empresa', type: 'Trufa' }) },
    ]
    return (
      <>
        <PageHeader title="Nueva factura" actions={<Link to="/crm/facturas"><Button variant="ghost">Volver a facturas</Button></Link>} />
        {orderBanner}
        <Card className="mx-auto flex w-full max-w-xl flex-col gap-4">
          <h2 className="font-semibold">1. Tipo de documento</h2>
          <div className="flex gap-2">
            {kinds.map((k) => (
              <button type="button" key={k} aria-pressed={kind === k} onClick={() => pickKind(k)} className={choice(kind === k)}>
                {KIND_LABELS[k]}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted">El recibo VDA se emite como particular; los datos fiscales de la empresa se añaden al pasarlo a Recibo REAGP.</p>
          {kinds.includes('trufa') && <p className="text-xs text-muted">La factura Trufa se emite a una empresa, con IVA del {pct(config.data?.vat_rates?.Trufa ?? 0)}.</p>}
          {kind === 'trufa' && (
            <>
              <h2 className="font-semibold">2. ¿Hoja de entrega o factura?</h2>
              <div className="grid gap-2 sm:grid-cols-2">
                {truffleOptions.map((o) => (
                  <button type="button" key={o.label} onClick={o.pick} className="flex min-h-16 flex-col rounded-lg border border-border bg-card px-3 py-2 text-left hover:border-primary">
                    <span className="font-medium">{o.label}</span>
                    <span className="text-xs text-muted">{o.hint}</span>
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted">
                Para facturar hojas de entrega ya guardadas, ve a <Link to="/crm/facturas/hojas-entrega" className="underline">Hojas de entrega</Link>.
              </p>
            </>
          )}
          {kind === 'reagp' && (
            <>
              <h2 className="font-semibold">2. ¿Con trazabilidad?</h2>
              <div className="grid gap-2 sm:grid-cols-2">
                {options.map((o) => (
                  <button type="button" key={o.label} onClick={o.pick} className="flex min-h-16 flex-col rounded-lg border border-border bg-card px-3 py-2 text-left hover:border-primary">
                    <span className="font-medium">{o.label}</span>
                    <span className="text-xs text-muted">{o.hint}</span>
                  </button>
                ))}
              </div>
            </>
          )}
        </Card>
      </>
    )
  }

  return (
    <>
      <PageHeader title="Nueva factura" actions={<Link to="/crm/facturas"><Button variant="ghost">Volver a facturas</Button></Link>} />
      {orderBanner}
      <form onSubmit={handleSubmit(review)} className="flex flex-col gap-6">
        <Card className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">{deliveryNote ? 'Hoja de entrega · Trufa' : receiptLabel(reagp, buyerType, traceability, invoiceType)}</h2>
            <Button type="button" variant="ghost" className="min-h-9" onClick={() => setChosen(false)}>Cambiar tipo</Button>
          </div>
          {deliveryNote && <p className="text-xs text-muted">Sin número y sin IVA. El IVA se añade al facturarla.</p>}
          {reagp && (
            <p className="text-xs text-muted">
              Se suma la compensación del {pct(config.data?.compensation_rate ?? 0.12)} y se resta la retención de IRPF del {pct(config.data?.withholding_rate ?? 0.02)}.
              {traceability && ` Las cantidades van en ${config.data?.weight_unit ?? 'kg'}.`}
            </p>
          )}
        </Card>

        <Card className="flex flex-col gap-3">
          <h2 className="font-semibold">{deliveryNote ? 'Fecha' : 'Fechas'}</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={deliveryNote ? 'Fecha de entrega *' : 'Fecha de expedición *'} error={errors.issue_date?.message}><Input type="date" {...register('issue_date')} /></Field>
            {!deliveryNote && <Field label="Fecha de operación *" error={errors.operation_date?.message}><Input type="date" {...register('operation_date')} /></Field>}
          </div>
        </Card>

        {!needsCompany && (
          <Card className="flex flex-col gap-3">
            <h2 className="font-semibold">Cliente particular</h2>
            <ContactPicker value={contactId} onChange={(id) => setValue('contact_id', id)} />
          </Card>
        )}

        {needsCompany && (
          <Card className="flex flex-col gap-4">
            <h2 className="font-semibold">Cliente</h2>
            {!order && <div className="flex gap-2">
              {(['existing', 'new'] as const).map((m) => (
                <button type="button" key={m} onClick={() => chooseMode(m)}
                  className={cn('min-h-11 flex-1 rounded-lg border px-3 text-sm font-medium', mode === m ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-card')}>
                  {m === 'existing' ? 'Empresa existente' : 'Empresa nueva'}
                </button>
              ))}
            </div>}

            {mode === 'existing' && (
              <div className="flex flex-col gap-3">
                {!order && <><div className="relative">
                  <Search className="absolute top-3.5 left-3 size-4 text-muted" />
                  <Input className="pl-9" placeholder="Buscar empresa por nombre, ciudad o NIF…" value={search} onChange={(e) => setSearch(e.target.value)} />
                </div>
                <div className="flex flex-col gap-1">
                  {companies.data?.items.map((c) => (
                    <button type="button" key={c.id} onClick={() => pick(c)}
                      className={cn('flex flex-col rounded-lg border px-3 py-2 text-left', picked?.id === c.id ? 'border-primary bg-primary-soft' : 'border-border')}>
                      <span className="font-medium">{c.name}</span>
                      <span className="text-xs text-muted">{[c.billing_name && c.billing_name !== c.name ? `Fiscal: ${c.billing_name}` : null, c.tax_id, c.city].filter(Boolean).join(' · ') || 'Sin datos de facturación'}</span>
                    </button>
                  ))}
                  {companies.data?.items.length === 0 && <p className="text-sm text-muted">Sin resultados. Prueba con «Empresa nueva».</p>}
                </div></>}
                {errors.company_id && <p className="text-xs text-danger">{errors.company_id.message}</p>}
                {picked && (
                  <div className="flex flex-col gap-1 rounded-lg border border-border p-3 text-sm">
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-semibold">Se facturará a</span>
                      <Button type="button" variant="ghost" className="min-h-9" onClick={() => setEditingBilling(true)}>
                        <Pencil className="size-4" /> {pending ? 'Completar datos' : 'Editar'}
                      </Button>
                    </div>
                    {pending && (
                      <p className="flex gap-2 text-danger"><TriangleAlert className="size-4 shrink-0" /> Faltan datos de facturación de esta empresa: complétalos para poder facturar.</p>
                    )}
                    <p>Nombre fiscal: <b>{picked.billing_name ?? '—'}</b></p>
                    <p>NIF/CIF: <b>{picked.tax_id ?? '—'}</b></p>
                    <p>Dirección fiscal: <b>{picked.billing_address ?? '—'}</b></p>
                  </div>
                )}
              </div>
            )}

            {mode === 'new' && (
              <>
                <p className="text-sm text-muted">Se creará la empresa como cliente con estos datos. Los de facturación son obligatorios.</p>
                <CompanyFields form={form as unknown as UseFormReturn<CompanyValues>} billingRequired hideRole contactInRow />
              </>
            )}
          </Card>
        )}

        <Card className="flex flex-col gap-4">
          <h2 className="font-semibold">Datos de la venta</h2>
          {fields.map((field, i) => (
            <div key={field.id} className="flex flex-col gap-3 rounded-lg border border-border p-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Producto *" error={errors.lines?.[i]?.product_id?.message}>
                  <Select {...register(`lines.${i}.product_id`, {
                    onChange: (e) => {
                      // Another product is no longer that line of the order, nor has its price
                      if (lines[i]?.order_item_id) {
                        if (agreedLine(i)) setValue(`lines.${i}.unit_price`, '')
                        setValue(`lines.${i}.order_item_id`, undefined)
                      }
                      const p = products.data?.find((x) => x.id === e.target.value)
                      if (p) {
                        setValue(`lines.${i}.unit`, p.base_unit)
                        // The description proposed for the previous product is replaced; one typed by hand is kept
                        const previous = products.data?.find((x) => x.id === lines[i]?.product_id)
                        const typed = lines[i]?.description.trim()
                        if (!typed || (previous && typed === printedDescription(previous))) {
                          setValue(`lines.${i}.description`, printedDescription(p), { shouldValidate: true })
                        }
                      }
                    },
                  })}>
                    <option value="" disabled>Elige un producto…</option>
                    {products.data?.map((p) => <option key={p.id} value={p.id}>{productLabel(p)}</option>)}
                  </Select>
                </Field>
                <Field label={deliveryNote ? 'Descripción *' : 'Descripción en la factura *'} error={errors.lines?.[i]?.description?.message}><Input {...register(`lines.${i}.description`)} /></Field>
                <Field label="Cantidad *" error={errors.lines?.[i]?.quantity?.message}><Input inputMode="decimal" {...register(`lines.${i}.quantity`)} /></Field>
                <Field label="Unidad *" error={errors.lines?.[i]?.unit?.message}><Input list="units" {...register(`lines.${i}.unit`)} /></Field>
                <Field label={reagp ? 'Precio final por unidad (lo que paga el cliente) *' : withVat || deliveryNote ? 'Precio por unidad (sin IVA) *' : 'Precio por unidad *'}
                  error={errors.lines?.[i]?.unit_price?.message}>
                  <Input inputMode="decimal" placeholder="0,00" readOnly={!!agreedLine(i)} {...register(`lines.${i}.unit_price`)} />
                  {reagp && nonNegative(lines[i]?.unit_price ?? '') && (
                    <span className="text-xs font-normal text-muted">
                      Base: {eur(num(lines[i].unit_price) / reagpFactor)}/{lines[i].unit || 'ud'} (la compensación y la retención se calculan sobre ella)
                    </span>
                  )}
                  {order && lines[i]?.order_item_id && (
                    <span className="text-xs font-normal text-muted">
                      {agreedLine(i) ? 'Precio acordado en el pedido.' : 'El pedido no tiene precio: el que pongas se guardará en él.'}
                    </span>
                  )}
                </Field>
                <div className="flex items-end justify-between">
                  <span className="text-sm">{withVat && !deliveryNote ? 'Total sin IVA' : reagp ? 'Base' : 'Total'}: <b>{lineAmount(i)}</b></span>
                  {fields.length > 1 && (
                    <button type="button" aria-label="Quitar línea" onClick={() => remove(i)} className="rounded-lg p-2 hover:bg-primary-soft"><Trash2 className="size-5" /></button>
                  )}
                </div>
              </div>
            </div>
          ))}
          <datalist id="units"><option value="kg" /><option value="unidad" /><option value="caja" /></datalist>
          <Button type="button" variant="outline" onClick={() => append({ ...emptyLine })}><Plus className="size-4" /> Añadir línea</Button>

          <div className="ml-auto w-full max-w-xs rounded-lg bg-primary-soft p-3 text-sm" aria-live="polite">
            <TotalsBreakdown totals={liveTotals} noVat={deliveryNote} />
          </div>

          <Field label={`Notas (aparecen en la ${deliveryNote ? 'hoja de entrega' : 'factura'})`}><Textarea {...register('notes')} /></Field>
        </Card>

        <Button type="submit" className="self-end" disabled={!!pending}>{deliveryNote ? 'Revisar hoja de entrega' : 'Revisar factura'}</Button>
      </form>

      {editingBilling && picked && (
        <Modal title={`Datos de ${picked.name}`} onClose={() => setEditingBilling(false)}>
          <CompanyForm company={picked} onDone={(updated) => { setPicked(updated); setEditingBilling(false) }} />
        </Modal>
      )}

      {reviewing && (
        <Modal title={deliveryNote ? 'Revisa la hoja de entrega' : 'Revisa la factura'} onClose={() => setReviewing(null)}>
          <div className="flex flex-col gap-4 text-sm">
            {deliveryNote
              ? <p><b>Hoja de entrega · Trufa</b> · Entrega {reviewing.issue_date} · Sin número y sin IVA</p>
              : <p><b>{receiptLabel(!!reviewing.reagp, reviewing.buyer_type ?? 'empresa', !!reviewing.traceability, reviewing.invoice_type)}</b> · Expedición {reviewing.issue_date} · Operación {reviewing.operation_date}</p>}
            {reviewing.buyer_type === 'empresa' ? (
              <div>
                <p className="font-semibold">{billing.name}</p>
                <p className="text-muted">{billing.taxId} · {billing.address}</p>
                {reviewing.new_company && <p className="mt-1 text-xs text-muted">Se creará la empresa «{reviewing.new_company.name}» ({(reviewing.new_company.type ?? []).join(', ')}).</p>}
              </div>
            ) : <p className="text-muted">Particular: ticket sin datos fiscales.</p>}
            <table className="w-full text-left">
              <thead className="text-muted"><tr><th>Producto</th><th className="text-right">Cant.</th><th className="text-right">{reviewing.reagp ? 'Precio final' : 'Precio'}</th><th className="text-right">{reviewing.reagp ? 'Base' : 'Total'}</th></tr></thead>
              <tbody>
                {reviewing.lines.map((l, i) => (
                  <tr key={i} className="border-t border-border">
                    <td className="py-1.5">
                      {productOf(l.product_id)?.name}
                      {productOf(l.product_id)?.species && <i className="block text-xs">{productOf(l.product_id)!.species}</i>}
                      <span className="block text-xs text-muted">{l.description}</span>
                    </td>
                    <td className="text-right">{l.quantity} {l.unit}</td>
                    <td className="text-right">{eur(l.final_unit_price ?? l.unit_price ?? 0)}</td>
                    <td className="text-right">{reviewTotals ? eur(reviewTotals.line_amounts[i]) : '…'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {reviewTotals ? (
              <div className="ml-auto w-72">
                <TotalsBreakdown totals={reviewTotals} emphasis noVat={deliveryNote} />
              </div>
            ) : <Spinner />}
            <ErrorMessage error={deliveryNote ? deliver.error : issue.error} />
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setReviewing(null)}>Volver a editar</Button>
              {deliveryNote ? (
                <Button loading={deliver.isPending} disabled={!reviewTotals}
                  onClick={() => deliver.mutate(reviewing, { onSuccess: (note) => { setReviewing(null); setDelivered(note) } })}>
                  Confirmar y guardar
                </Button>
              ) : (
                <Button loading={issue.isPending} disabled={!reviewTotals}
                  onClick={() => issue.mutate(reviewing, { onSuccess: (inv) => { setReviewing(null); setIssued(inv) } })}>
                  Confirmar y generar
                </Button>
              )}
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}
