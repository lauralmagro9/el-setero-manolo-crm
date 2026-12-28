import { resendInvoice, setInvoiceEmailStatus, useApiMutation, useInvoiceConfig } from '@/lib/hooks'
import type { EmailStatus, Invoice } from '@/lib/types'
import { ErrorMessage, StatusSelect } from './ui'

const LABELS: Record<EmailStatus, string> = { pending: 'Pendiente de envío', sent: 'Enviada', failed: 'Error de envío' }
const TONES = { pending: 'yellow', sent: 'green', failed: 'red' } as const

/** Whether a document was sent to the customer: recorded by hand, or emailed now with its last option. */
export default function EmailStatusSelect({ invoice }: { invoice: Invoice }) {
  const resend = useApiMutation(() => resendInvoice(invoice.id))
  const marking = useApiMutation((sent: boolean) => setInvoiceEmailStatus(invoice.id, sent))
  // Stays disabled until the server confirms that emailing is enabled
  const emailEnabled = useInvoiceConfig().data?.email_enabled ?? false
  return (
    <>
      <StatusSelect
        aria-label={`Estado del envío de ${invoice.invoice_number}`} tone={TONES[invoice.email_status]}
        value={invoice.email_status} disabled={resend.isPending || marking.isPending}
        onChange={(e) => (e.target.value === 'send' ? resend.mutate(undefined) : marking.mutate(e.target.value === 'sent'))}
      >
        <option value="pending">{LABELS.pending}</option>
        <option value="sent">{LABELS.sent}</option>
        {invoice.email_status === 'failed' && <option value="failed" disabled>{LABELS.failed}</option>}
        {/* The only choice that emails: the others just record the state */}
        {invoice.email_status !== 'sent' && (
          <option value="send" disabled={!emailEnabled}>{emailEnabled ? 'Enviar por correo ahora' : 'Enviar por correo (desactivado)'}</option>
        )}
      </StatusSelect>
      <ErrorMessage error={resend.error ?? marking.error} />
    </>
  )
}
