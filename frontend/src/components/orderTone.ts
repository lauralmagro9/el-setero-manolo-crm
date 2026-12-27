import type { OrderStatus } from '@/lib/types'
import type { Tone } from './ui'

/** Colour of each order status, a different one for each. */
export const ORDER_TONE: Record<OrderStatus, Tone> = {
  Nuevo: 'order-blue', 'Acordando precio': 'order-yellow', 'Esperando confirmación': 'order-orange',
  Confirmado: 'order-violet', Entregado: 'order-green', Cancelado: 'order-red',
}
