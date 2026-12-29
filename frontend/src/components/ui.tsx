import { Loader2, X } from 'lucide-react'
import {
  forwardRef, useCallback, useEffect, useId, useRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode,
  type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from 'react'
import { createPortal } from 'react-dom'
import { cn } from '@/lib/utils'
import { UnsavedContext } from './modalGuard'

const field =
  'w-full rounded-lg border border-border bg-card px-3 py-2.5 text-base text-foreground placeholder:text-muted ' +
  'focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-60'

type ButtonVariant = 'primary' | 'accent' | 'outline' | 'ghost' | 'danger'
const variants: Record<ButtonVariant, string> = {
  primary: 'bg-primary text-primary-foreground hover:bg-primary-hover',
  accent: 'bg-accent text-accent-foreground hover:bg-accent-strong',
  outline: 'border border-border bg-card text-foreground hover:bg-primary-soft',
  ghost: 'text-foreground hover:bg-primary-soft',
  danger: 'bg-danger text-white hover:opacity-90',
}

export function Button({
  variant = 'primary', loading, className, children, disabled, ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; loading?: boolean }) {
  return (
    <button
      disabled={disabled || loading}
      className={cn(
        'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-colors disabled:opacity-60',
        variants[variant], className,
      )}
      {...props}
    >
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  )
}

/** Compact dropdown that shows a status with its colour and changes it in place (table rows). */
export function StatusSelect({ tone, className, children, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { tone: Tone }) {
  return (
    <select
      className={cn('min-h-9 cursor-pointer rounded-full border border-transparent px-2 text-xs font-medium disabled:opacity-60 ' +
        'focus:outline-none focus:ring-2 focus:ring-primary [&>option]:bg-card [&>option]:text-foreground', tones[tone], className)}
      {...props}
    >
      {children}
    </select>
  )
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => <input ref={ref} className={cn(field, className)} {...props} />,
)
export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => <textarea ref={ref} rows={3} className={cn(field, className)} {...props} />,
)
export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, children, ...props }, ref) => (
    <select ref={ref} className={cn(field, className)} {...props}>{children}</select>
  ),
)

/** A label with its control and an optional error message. */
export function Field({ label, error, children, className }: {
  label: string; error?: string; children: ReactNode; className?: string
}) {
  return (
    <label className={cn('flex flex-col gap-1.5 text-sm font-medium', className)}>
      <span>{label}</span>
      {children}
      {error && <span className="text-xs font-normal text-danger">{error}</span>}
    </label>
  )
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn('rounded-xl border border-border bg-card p-4', className)}>{children}</div>
}

export type Tone = 'neutral' | 'green' | 'yellow' | 'red' | OrderTone
/** One colour per order status: the same in light and dark mode, so they never look alike. */
type OrderTone = 'order-blue' | 'order-yellow' | 'order-orange' | 'order-violet' | 'order-green' | 'order-red'
const tones: Record<Tone, string> = {
  neutral: 'bg-primary-soft text-foreground',
  green: 'bg-primary text-primary-foreground',
  yellow: 'bg-accent text-accent-foreground',
  red: 'bg-danger text-white',
  'order-blue': 'bg-sky-700 text-white',
  'order-yellow': 'bg-yellow-300 text-black',
  'order-orange': 'bg-orange-400 text-black',
  'order-violet': 'bg-violet-700 text-white',
  'order-green': 'bg-green-700 text-white',
  'order-red': 'bg-red-700 text-white',
}
/** Button that switches one option of a filter on or off; when on it takes the colour of the option. */
export function ToggleChip({ tone = 'green', on, className, children, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone; on: boolean }) {
  return (
    <button type="button" aria-pressed={on}
      className={cn('min-h-9 rounded-full border px-3 text-xs font-medium focus:outline-none focus:ring-2 focus:ring-primary',
        on ? `border-transparent ${tones[tone]}` : 'border-border bg-card text-foreground hover:bg-primary-soft', className)}
      {...props}>
      <span className={cn('mr-1.5 inline-block size-2.5 rounded-full border border-white/60', tones[tone])} />{children}
    </button>
  )
}

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={cn('inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium', tones[tone])}>
      {children}
    </span>
  )
}

export function Spinner() {
  return (
    <div className="flex justify-center p-8 text-primary"><Loader2 className="size-6 animate-spin" /></div>
  )
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="rounded-xl border border-dashed border-border p-8 text-center text-muted">{children}</p>
}

export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <p role="alert" className="rounded-lg border border-danger p-3 text-sm text-danger">
      {error instanceof Error ? error.message : 'Ha ocurrido un error'}
    </p>
  )
}

export function PageHeader({ title, actions }: { title: string; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-bold">{title}</h1>
      <div className="flex flex-wrap gap-2">{actions}</div>
    </div>
  )
}

/** Open dialogs, the one on top last: Escape only closes that one. */
const openModals: string[] = []

/**
 * Dialog: a bottom sheet on phones, a centred panel on larger screens.
 * It is rendered in `document.body` and keeps its submit events to itself, so a form inside it can be
 * opened from another form without nesting them (a nested form reloads the page when sent).
 * Closing it by hand asks first when something was changed and not saved; a dialog that stays open after
 * saving passes a `savedKey` that changes with each save.
 */
export function Modal({ title, onClose, savedKey, children }: {
  title: string; onClose: () => void; savedKey?: string | number; children: ReactNode
}) {
  const unsaved = useRef(false)
  const pressedOutside = useRef(false)
  const markUnsaved = useCallback(() => { unsaved.current = true }, [])
  useEffect(() => { unsaved.current = false }, [savedKey])

  const close = useCallback(() => {
    if (!unsaved.current || confirm('Hay cambios sin guardar. ¿Cerrar y perderlos?')) onClose()
  }, [onClose])

  const id = useId()
  useEffect(() => {
    openModals.push(id)
    return () => { openModals.splice(openModals.indexOf(id), 1) }
  }, [id])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && openModals.at(-1) === id && close()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [close, id])
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/50 sm:items-center"
      // Only a press that starts and ends outside: selecting text and letting go outside does not close it
      onMouseDown={(e) => { pressedOutside.current = e.target === e.currentTarget }}
      onClick={(e) => { if (pressedOutside.current && e.target === e.currentTarget) close() }}
      onChange={(e) => { e.stopPropagation(); markUnsaved() }}
      onSubmit={(e) => e.stopPropagation()}>
      <div
        role="dialog" aria-modal="true" aria-label={title}
        className="max-h-[92dvh] w-full overflow-y-auto rounded-t-2xl bg-background p-5 sm:max-w-xl sm:rounded-2xl"
        onClick={(e) => {
          e.stopPropagation()
          if ((e.target as Element).closest('[aria-pressed]')) markUnsaved() // options chosen with buttons
        }}
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-xl font-bold">{title}</h2>
          <button type="button" onClick={close} aria-label="Cerrar" className="rounded-lg p-2 hover:bg-primary-soft"><X className="size-5" /></button>
        </div>
        <UnsavedContext value={markUnsaved}>{children}</UnsavedContext>
      </div>
    </div>,
    document.body,
  )
}
