import { useQuery } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import {
  addPayment, convertToReagp, deletePayment, previewInvoice, rectifyInvoice, useApiMutation, useCompanies, useInvoiceConfig, voidInvoice,
} from '@/lib/hooks'
import { PAYMENT_METHODS, type FiscalData, type Invoice, type InvoiceLinePayload, type InvoiceTotals, type PaymentMethod } from '@/lib/types'
import { formatDate, formatDateTime, formatMoney, formatPercent } from '@/lib/utils'
import { Button, ErrorMessage, Field, Input, Modal, Select, Textarea } from './ui'

/** Base, VAT, REAGP amounts and total of some lines, as the server will compute them. */
export function Totals({ totals, before }: { totals?: InvoiceTotals; before?: number }) {
  if (!totals) return null
  const reagp = Number(totals.compensation_rate) > 0
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 rounded-lg bg-primary-soft p-3 text-sm">
      <dt>Base</dt><dd className="text-right">{formatMoney(totals.taxable_base)}</dd>
      {Number(totals.vat_rate) > 0 && (
        <><dt>IVA ({formatPercent(totals.vat_rate)})</dt><dd className="text-right">{formatMoney(totals.vat_amount)}</dd></>
      )}
      {reagp && (
        <>
          <dt>Compensación REAGP</dt><dd className="text-right">+{formatMoney(totals.compensation_amount)}</dd>
          <dt>Retención IRPF</dt><dd className="text-right">−{formatMoney(totals.withholding_amount)}</dd>
        </>
      )}
      <dt className="font-semibold">Total</dt><dd className="text-right font-semibold">{formatMoney(totals.total)}</dd>
      {before !== undefined && (
        <>
          <dt className="text-muted">Antes</dt><dd className="text-right text-muted">{formatMoney(before)}</dd>
        </>
      )}
    </dl>
  )
}

/**
 * Covers a traceability document with a REAGP receipt. A ticket to an individual needs the company
 * that receives the receipt (it must have its billing data): the one its contact works for is
 * proposed. The ticket is replaced by a VDA receipt with that data.
 */
export function ConvertDialog({ invoice, onClose, onDone }: {
  invoice: Invoice; onClose: () => void
  /** Called with the REAGP receipt once issued (e.g. to open it). */
  onDone?: (receipt: Invoice) => void
}) {
  const companyId = invoice.company_id
  const suggested = invoice.suggested_company
  const [chosen, setChosen] = useState(suggested?.id ?? '')
  const companies = useCompanies({ page_size: 100 })
  // The proposed company is offered even when it is not among the first ones listed
  const options = [...(suggested ? [suggested] : []), ...(companies.data?.items ?? []).filter((c) => c.id !== suggested?.id)]
  // The customer pays the same with or without receipt: the prices of the document are final prices
  const lines = invoice.items.map((l) => ({ quantity: l.quantity, final_unit_price: l.unit_price }))
  const preview = useQuery({
    queryKey: ['invoice-preview', 'reagp', lines],
    queryFn: () => previewInvoice(lines, 'VDA', true),
  })
  const before = Number(invoice.totals?.total ?? 0)
  const same = preview.data && Math.abs(Number(preview.data.total) - before) < 0.005
  const convert = useApiMutation(() => convertToReagp({
    source_id: invoice.id, company_id: companyId ? null : chosen || null,
  }))

  return (
    <Modal title="Convertir en Recibo REAGP" onClose={onClose}>
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          El documento <strong>{invoice.invoice_number}</strong> quedará como «Convertido» y solo contará el nuevo
          recibo. Lo cobrado pasa al recibo.
          {invoice.buyer_type === 'particular' && ' Como es un recibo VDA a particular, se sustituye por uno nuevo, con el siguiente número y los datos fiscales de la empresa; en las observaciones de ambos queda a cuál sustituye.'}
        </p>
        {companyId ? (
          <p className="text-sm">Cliente: <strong>{invoice.customer_name}</strong></p>
        ) : (
          <Field label="Empresa que recibe el recibo *">
            <Select value={chosen} onChange={(e) => setChosen(e.target.value)}>
              <option value="">Elige una empresa…</option>
              {options.map((c) => (
                <option key={c.id} value={c.id}>{c.name}{c.id === suggested?.id ? ' (empresa del contacto)' : ''}</option>
              ))}
            </Select>
            <span className="text-xs font-normal text-muted">Se usan sus datos fiscales: necesita nombre fiscal, NIF/CIF y dirección fiscal.</span>
          </Field>
        )}
        <Totals totals={preview.data} before={same ? undefined : before} />
        {same && <p className="text-sm">El cliente paga lo mismo: <strong>{formatMoney(before)}</strong>. La base se calcula para que, con la compensación y la retención, salga ese total.</p>}
        <ErrorMessage error={convert.error ?? preview.error} />
        <Button loading={convert.isPending} disabled={!companyId && !chosen}
          onClick={() => convert.mutate(undefined, { onSuccess: (saved) => { onClose(); onDone?.(saved) } })}>
          Emitir Recibo REAGP
        </Button>
      </div>
    </Modal>
  )
}

/** Voids an issued document after asking why; it keeps its number but no longer counts. */
export function VoidDialog({ invoice, onClose }: { invoice: Invoice; onClose: () => void }) {
  const [reason, setReason] = useState('')
  const mutation = useApiMutation(() => voidInvoice(invoice.id, reason.trim()))
  return (
    <Modal title={`Anular ${invoice.invoice_number}`} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          El documento se conserva con su número, marcado como anulado, y deja de contar en las ventas.
          {invoice.rectified_invoice && invoice.rectification_type === 'diferencias'
            ? ` Se deshace su ajuste: ${invoice.rectified_invoice.invoice_number} vuelve a su importe anterior.`
            : invoice.rectified_invoice
            ? ` El documento ${invoice.rectified_invoice.invoice_number} vuelve a contar, con su documento de trazabilidad.`
            : invoice.sources.length > 0 && ' Su documento de trazabilidad vuelve a quedar pendiente de convertir.'}
        </p>
        <Field label="Motivo *"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <ErrorMessage error={mutation.error} />
        <Button variant="danger" loading={mutation.isPending} disabled={!reason.trim()}
          onClick={() => mutation.mutate(undefined, { onSuccess: onClose })}>
          Anular documento
        </Button>
      </div>
    </Modal>
  )
}

/** Dropdown with the VAT rates a document can be corrected to (and the one it has). */
export function VatSelect({ value, current, onChange }: { value: string; current: string; onChange: (rate: string) => void }) {
  const options = useInvoiceConfig().data?.vat_options ?? []
  const rates = [...new Set([...options, current].map(Number))].sort((a, b) => a - b)
  return (
    <Select aria-label="IVA aplicado" value={Number(value)} onChange={(e) => onChange(e.target.value)}>
      {rates.map((rate) => <option key={rate} value={rate}>{formatPercent(rate)}</option>)}
    </Select>
  )
}

type LineDraft = InvoiceLinePayload & { unit_price: string }

/** Fiscal data printed on a document. */
const printed = (invoice: Invoice): FiscalData => ({
  name: invoice.customer_name, tax_id: invoice.customer_tax_id, address: invoice.customer_address,
})

/**
 * Issues a rectifying document with the right lines and, for a document to a company, the right fiscal
 * data (`fiscal`, pre-filled with what it printed) or VAT rate (`vat`). When any of these two changes it is by substitution
 * (the original stays as "rectificada"); otherwise by differences (only the adjustment is issued and the
 * original keeps counting). The lines start as they stand with the earlier differences applied.
 */
export function RectifyDialog({ invoice, fiscal, vat, onClose, onDone }: {
  invoice: Invoice; fiscal?: FiscalData; vat?: string; onClose: () => void
  /** Called with the rectifying document once issued (e.g. to open it). */
  onDone?: (rectifying: Invoice) => void
}) {
  const [reason, setReason] = useState('')
  const withFiscal = !!invoice.company_id
  const [customer, setCustomer] = useState<FiscalData>(() => fiscal ?? printed(invoice))
  const [updateClient, setUpdateClient] = useState(false)
  const original = printed(invoice)
  const fiscalChanged = withFiscal && (['name', 'tax_id', 'address'] as const).some((k) => (customer[k] ?? '') !== (original[k] ?? ''))
  const reagp = Number(invoice.compensation_rate ?? 0) > 0
  // On a REAGP receipt the price edited is the final one (what the customer pays), as when it was agreed
  const factor = (1 + Number(invoice.compensation_rate ?? 0)) * (1 - Number(invoice.withholding_rate ?? 0))
  const [lines, setLines] = useState<LineDraft[]>(() => (invoice.current_items ?? invoice.items).map((l) => ({
    product_id: l.product_id ?? '', description: l.description, unit: l.unit, quantity: l.quantity,
    unit_price: reagp ? String(Math.round(Number(l.unit_price) * factor * 100) / 100) : l.unit_price,
  })))
  const currentVat = invoice.totals?.vat_rate ?? '0'
  const [vatRate, setVatRate] = useState(vat ?? currentVat)
  const vatChanged = Number(vatRate) !== Number(currentVat)
  const byDifferences = !fiscalChanged && !vatChanged
  // What the customer owes now: the document with its earlier rectifications by differences
  const current = Number(invoice.current_total ?? invoice.due_amount)
  const valid = lines.length > 0 && lines.every((l) => l.product_id && Number(l.quantity) > 0 && Number(l.unit_price) >= 0)
  const price = (value?: string | null) => (reagp ? { unit_price: null, final_unit_price: value } : { unit_price: value, final_unit_price: null })
  const preview = useQuery({
    queryKey: ['invoice-preview', invoice.invoice_type, reagp, lines, vatRate],
    queryFn: () => previewInvoice(lines.map((l) => ({ quantity: l.quantity, ...price(l.unit_price) })), invoice.invoice_type, reagp, vatRate),
    enabled: valid,
  })
  const mutation = useApiMutation(() => rectifyInvoice(invoice.id, {
    reason: reason.trim(), lines: lines.map((l) => ({ ...l, ...price(l.unit_price) })),
    ...(vatChanged ? { vat_rate: vatRate } : {}),
    ...(withFiscal && (fiscalChanged || updateClient) ? {
      customer_name: customer.name?.trim() || null, customer_tax_id: customer.tax_id?.trim() || null,
      customer_address: customer.address?.trim() || null, update_client: updateClient,
    } : {}),
  }))
  const fiscalComplete = !withFiscal || !!(customer.name?.trim() && customer.tax_id?.trim() && customer.address?.trim())
  const update = (index: number, patch: Partial<LineDraft>) =>
    setLines(lines.map((l, i) => (i === index ? { ...l, ...patch } : l)))

  return (
    <Modal title={`Rectificar ${invoice.invoice_number}`} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          {byDifferences
            ? 'Rectificación por diferencias: corrige las cantidades o los precios y se emite un documento solo con la diferencia (positiva o negativa). El original sigue vigente y el total se cobra en él.'
            : 'Rectificación por sustitución (cambian los datos fiscales o el IVA): se emite un documento completo con las líneas correctas. El original se conserva como «Rectificada» y deja de contar; lo cobrado pasa al nuevo.'}
        </p>
        {lines.map((line, index) => (
          <div key={index} className="grid grid-cols-[1fr_auto] gap-2 rounded-lg border border-border p-3">
            <Input aria-label="Descripción" value={line.description} onChange={(e) => update(index, { description: e.target.value })} />
            <button type="button" aria-label="Quitar línea" className="rounded-lg p-2 hover:bg-primary-soft"
              onClick={() => setLines(lines.filter((_, i) => i !== index))}><Trash2 className="size-4" /></button>
            <div className="col-span-2 grid grid-cols-2 gap-2">
              <Field label={`Cantidad (${line.unit})`}>
                <Input inputMode="decimal" value={line.quantity} onChange={(e) => update(index, { quantity: e.target.value.replace(',', '.') })} />
              </Field>
              <Field label={reagp ? `Precio final/${line.unit} (lo que paga)` : `Precio/${line.unit} sin impuestos`}>
                <Input inputMode="decimal" value={line.unit_price} onChange={(e) => update(index, { unit_price: e.target.value.replace(',', '.') })} />
              </Field>
            </div>
          </div>
        ))}
        {Number(currentVat) > 0 && (
          <Field label="IVA"><VatSelect value={vatRate} current={currentVat} onChange={setVatRate} /></Field>
        )}
        <Totals totals={valid ? preview.data : undefined} before={current} />
        {byDifferences && valid && preview.data && (
          <p className="text-sm">
            Diferencia que se emite: <strong>{formatMoney(Number(preview.data.total) - current)}</strong>
          </p>
        )}
        {withFiscal && (
          <fieldset className="flex flex-col gap-2 rounded-lg border border-border p-3">
            <legend className="px-1 text-sm font-semibold">Datos fiscales</legend>
            <Field label="Nombre fiscal *"><Input value={customer.name ?? ''} onChange={(e) => setCustomer({ ...customer, name: e.target.value })} /></Field>
            <Field label="NIF/CIF *"><Input value={customer.tax_id ?? ''} onChange={(e) => setCustomer({ ...customer, tax_id: e.target.value })} /></Field>
            <Field label="Dirección fiscal *"><Input value={customer.address ?? ''} onChange={(e) => setCustomer({ ...customer, address: e.target.value })} /></Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="size-5 accent-primary" checked={updateClient} onChange={(e) => setUpdateClient(e.target.checked)} />
              Actualizar también la ficha del cliente
            </label>
          </fieldset>
        )}
        {invoice.traceability_number && (
          <p className="text-xs text-muted">Si cambian los productos, las cantidades o los datos fiscales, también se emite un nuevo documento de trazabilidad.</p>
        )}
        <Field label="Motivo de la rectificación *"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <ErrorMessage error={mutation.error ?? preview.error} />
        <Button loading={mutation.isPending} disabled={!valid || !reason.trim() || !fiscalComplete}
          onClick={() => mutation.mutate(undefined, { onSuccess: (saved) => { onClose(); onDone?.(saved) } })}>
          {byDifferences ? 'Emitir rectificativo por diferencias' : 'Emitir rectificativo por sustitución'}
        </Button>
      </div>
    </Modal>
  )
}

/** The payments of a document: what was collected, how, and a form for a new (possibly partial) one. */
export function PaymentsDialog({ invoice, onClose }: { invoice: Invoice; onClose: () => void }) {
  const [amount, setAmount] = useState(invoice.outstanding_amount)
  const [method, setMethod] = useState<PaymentMethod | ''>('')
  const [reference, setReference] = useState('')
  const add = useApiMutation(() => addPayment(invoice.id, {
    amount: amount.replace(',', '.'), method: method || null, reference: reference.trim() || null,
  }))
  const remove = useApiMutation((paymentId: string) => deletePayment(invoice.id, paymentId))
  const collectable = invoice.status === 'emitida' && Number(invoice.outstanding_amount) > 0

  return (
    <Modal title={`Cobros de ${invoice.invoice_number}`} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 rounded-lg bg-primary-soft p-3 text-sm">
          <dt>Total</dt><dd className="text-right">{formatMoney(invoice.totals?.total ?? 0)}</dd>
          <dt>Cobrado</dt><dd className="text-right">{formatMoney(invoice.paid_amount)}</dd>
          <dt className="font-semibold">Pendiente</dt><dd className="text-right font-semibold">{formatMoney(invoice.outstanding_amount)}</dd>
          {invoice.due_date && (<><dt className="text-muted">Vence</dt><dd className="text-right text-muted">{formatDate(invoice.due_date)}</dd></>)}
        </dl>
        {invoice.payments.length > 0 && (
          <ul className="flex flex-col gap-2 text-sm">
            {invoice.payments.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-2 rounded-lg border border-border p-2">
                <span>
                  <b>{formatMoney(p.amount)}</b> · {formatDateTime(p.paid_at)}
                  {p.method && ` · ${p.method}`}{p.reference && ` · ${p.reference}`}
                </span>
                <button type="button" aria-label="Quitar cobro" className="rounded-lg p-2 hover:bg-primary-soft"
                  disabled={remove.isPending} onClick={() => confirm('¿Quitar este cobro?') && remove.mutate(p.id)}>
                  <Trash2 className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {collectable && (
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Importe">
              <Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </Field>
            <Field label="Forma de pago">
              <Select value={method} onChange={(e) => setMethod(e.target.value as PaymentMethod | '')}>
                <option value="">—</option>
                {PAYMENT_METHODS.map((m) => <option key={m} value={m} className="capitalize">{m}</option>)}
              </Select>
            </Field>
            <Field label="Referencia"><Input value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
          </div>
        )}
        <ErrorMessage error={add.error ?? remove.error} />
        {collectable && (
          <Button loading={add.isPending} disabled={!(Number(amount.replace(',', '.')) > 0)}
            onClick={() => add.mutate(undefined, { onSuccess: (saved) => setAmount(saved.outstanding_amount) })}>
            Registrar cobro
          </Button>
        )}
      </div>
    </Modal>
  )
}
