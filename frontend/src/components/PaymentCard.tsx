import { useState } from 'react'
import { setInvoicePaid, setPaymentMethod, useApiMutation } from '@/lib/hooks'
import { PAYMENT_METHODS, type Invoice, type PaymentMethod } from '@/lib/types'
import { formatDate, formatMoney } from '@/lib/utils'
import { Card, ErrorMessage, Field, Select, ToggleChip } from './ui'

/** Dropdown with the payment methods; empty when it is not known. */
function MethodSelect({ value, disabled, onChange }: {
  value: PaymentMethod | null; disabled?: boolean; onChange: (method: PaymentMethod | null) => void
}) {
  return (
    <Select value={value ?? ''} disabled={disabled} onChange={(e) => onChange((e.target.value || null) as PaymentMethod | null)}>
      <option value="">Sin indicar</option>
      {PAYMENT_METHODS.map((m) => <option key={m} value={m}>{m[0].toUpperCase() + m.slice(1)}</option>)}
    </Select>
  )
}

/** Whether a document is paid and how: both are changed in place (partial payments, in "Cobros"). */
export default function PaymentCard({ invoice }: { invoice: Invoice }) {
  // Method for the payment that "Pagada" will record
  const [method, setMethod] = useState<PaymentMethod | null>(null)
  const pay = useApiMutation((paid: boolean) => setInvoicePaid(invoice.id, paid, method))
  const change = useApiMutation(({ id, next }: { id: string; next: PaymentMethod | null }) => setPaymentMethod(invoice.id, id, next))
  const { payments, paid } = invoice
  const markUnpaid = () => {
    const what = payments.length === 1 ? 'el cobro registrado' : `los ${payments.length} cobros registrados`
    if (payments.length === 0 || confirm(`Se quitará ${what} de ${invoice.invoice_number}. ¿Marcar como pendiente?`)) pay.mutate(false)
  }
  return (
    <Card className="mb-6 flex flex-col gap-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-lg font-semibold">Pago</h2>
        <ToggleChip tone="yellow" on={!paid} disabled={pay.isPending} onClick={() => paid && markUnpaid()}>Pendiente de pago</ToggleChip>
        <ToggleChip tone="green" on={paid} disabled={pay.isPending} onClick={() => !paid && pay.mutate(true)}>Pagada</ToggleChip>
      </div>
      {payments.map((p) => (
        <div key={p.id} className="flex flex-wrap items-end gap-3">
          <p className="min-w-48 pb-3"><b>{formatMoney(p.amount)}</b> · {formatDate(p.paid_at)}{p.reference && ` · ${p.reference}`}</p>
          <Field label="Método de pago" className="w-52">
            <MethodSelect value={p.method} disabled={change.isPending} onChange={(next) => change.mutate({ id: p.id, next })} />
          </Field>
        </div>
      ))}
      {!paid && (
        <div className="flex flex-wrap items-end gap-3">
          <p className="min-w-48 pb-3">Pendiente: <b>{formatMoney(invoice.outstanding_amount)}</b></p>
          <Field label="Método de pago" className="w-52"><MethodSelect value={method} onChange={setMethod} /></Field>
          <p className="pb-3 text-muted">Elige el método y pulsa «Pagada».</p>
        </div>
      )}
      <ErrorMessage error={pay.error ?? change.error} />
    </Card>
  )
}
