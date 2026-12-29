/** Join CSS class names, ignoring falsy values. */
export function cn(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(' ')
}

/** "12 nov 2026, 10:30" in Spanish. The API sends naive local timestamps. */
export function formatDateTime(value: string): string {
  return new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

export function formatDate(value: string): string {
  return new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium' }).format(new Date(value))
}

/** Current local time as the value of an <input type="datetime-local">. */
export function nowLocalInput(): string {
  const d = new Date()
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset())
  return d.toISOString().slice(0, 16)
}

/** "Marta Ruiz" from a first and an optional last name. */
export function fullName(first: string, last: string | null): string {
  return [first, last].filter(Boolean).join(' ')
}

/** "02:35" from a number of seconds. */
export function formatClock(seconds: number): string {
  const m = Math.floor(seconds / 60)
  return `${String(m).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
}

/** Empty strings become null so the API stores them as missing values. */
export function blankToNull<T extends Record<string, unknown>>(data: T): T {
  return Object.fromEntries(
    Object.entries(data).map(([k, v]) => [k, v === '' ? null : v]),
  ) as T
}

/** Today as the value of an <input type="date"> (local time). */
export function todayInput(): string {
  return nowLocalInput().slice(0, 10)
}

/** Tomorrow as YYYY-MM-DD, in local time. */
export function tomorrowInput(): string {
  const day = new Date()
  day.setDate(day.getDate() + 1)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`
}

/** Sunday of the current week (weeks start on Monday) as YYYY-MM-DD, in local time. */
export function endOfWeekInput(): string {
  const day = new Date()
  day.setDate(day.getDate() + ((7 - day.getDay()) % 7))
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`
}

const EURO = new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR' })

/** An amount in euros the Spanish way (1.234,50 €), from the decimal strings the API returns. */
export function formatMoney(value: string | number): string {
  return EURO.format(Number(value))
}

/** Ask before marking a document as pending, which removes its recorded payments (nothing to ask without them). */
export function confirmUnpaid(invoice: { invoice_number: string | null; payments: unknown[] }): boolean {
  const count = invoice.payments.length
  const what = count === 1 ? 'Se quitará el cobro registrado' : `Se quitarán los ${count} cobros registrados`
  return count === 0 || confirm(`${what} de ${invoice.invoice_number}. ¿Marcar como pendiente?`)
}

/** A fraction as a percentage: 0.04 -> "4 %". */
export function formatPercent(fraction: string | number): string {
  return `${(Number(fraction) * 100).toLocaleString('es-ES', { maximumFractionDigits: 2 })} %`
}

const MAX_LABEL_DESCRIPTION = 60

/** Name, species and (shortened) description of a product: tells apart the ones that share their name. */
export function productLabel(p: { name: string; species?: string | null; description?: string | null }): string {
  const text = p.description?.replace(/\s+/g, ' ').trim()
  const short = text && text.length > MAX_LABEL_DESCRIPTION ? `${text.slice(0, MAX_LABEL_DESCRIPTION)}…` : text
  return [p.name, p.species, short].filter(Boolean).join(' · ')
}
