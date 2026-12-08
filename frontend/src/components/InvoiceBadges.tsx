import { TriangleAlert } from 'lucide-react'
import type { InvoiceStatus } from '@/lib/types'
import { Badge } from './ui'

/** Colour of the badge of each stored state of a document. */
export const STATUS_TONE: Record<InvoiceStatus, 'neutral' | 'green' | 'yellow' | 'red'> = {
  borrador: 'neutral', emitida: 'green', anulada: 'red', convertido: 'neutral', rectificada: 'neutral', sustituido: 'neutral',
}

/** Warning shown on a document whose company no longer has the fiscal data it printed. */
export function FiscalChangedBadge() {
  return <Badge tone="yellow"><TriangleAlert className="mr-1 inline size-3" />Datos fiscales cambiados</Badge>
}
