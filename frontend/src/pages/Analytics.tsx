import type { ReactNode } from 'react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, ErrorMessage, Field, Input, PageHeader, Spinner } from '@/components/ui'
import { useAnalytics } from '@/lib/hooks'
import { formatMoney, todayInput } from '@/lib/utils'

const pct = (v: string | null) => (v === null ? '—' : `${(Number(v) * 100).toLocaleString('es-ES', { maximumFractionDigits: 1 })} %`)
const num = (v: string | number, digits = 1) => Number(v).toLocaleString('es-ES', { maximumFractionDigits: digits })
const MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
const monthLabel = (ym: string) => `${MONTHS[Number(ym.slice(5)) - 1]} ${ym.slice(2, 4)}`

/** A headline figure. */
function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card className="flex flex-col gap-1">
      <h2 className="text-sm font-semibold">{label}</h2>
      <p className="text-2xl font-bold text-primary">{value}</p>
      {note && <p className="text-xs text-muted">{note}</p>}
    </Card>
  )
}

/** Titled block of the page. */
function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <Card className="flex flex-col gap-3">
      <div>
        <h2 className="font-semibold">{title}</h2>
        {note && <p className="text-xs text-muted">{note}</p>}
      </div>
      {children}
    </Card>
  )
}

/**
 * Rows with a horizontal bar each (one series, so no legend: the section title names it).
 * The value is written beside the bar, so the bar only adds the comparison.
 */
function Bars({ rows }: { rows: { label: ReactNode; value: number; text: string; detail?: string }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 0)
  if (rows.length === 0) return <p className="text-sm text-muted">Sin datos en este periodo.</p>
  return (
    <ul className="flex flex-col gap-2">
      {rows.map((r, i) => (
        <li key={i} className="grid grid-cols-[minmax(6rem,10rem)_1fr_auto] items-center gap-3 text-sm"
          title={r.detail ? `${r.text} · ${r.detail}` : r.text}>
          <span className="truncate">{r.label}</span>
          <span className="h-3 rounded-r bg-primary-soft">
            <span className="block h-3 rounded-r bg-primary" style={{ width: `${max ? (r.value / max) * 100 : 0}%` }} />
          </span>
          <span className="text-right tabular-nums">{r.text}</span>
        </li>
      ))}
    </ul>
  )
}

/** Monthly revenue as columns, each with its amount on hover and the month below. */
function MonthColumns({ months }: { months: { month: string; revenue: string; documents: number }[] }) {
  const max = Math.max(...months.map((m) => Number(m.revenue)), 0)
  if (months.length === 0) return <p className="text-sm text-muted">Sin ventas en este periodo.</p>
  return (
    <div className="flex h-48 items-end gap-2 border-b border-border pb-1">
      {months.map((m) => (
        <div key={m.month} className="group flex h-full flex-1 flex-col items-center justify-end gap-1"
          title={`${monthLabel(m.month)}: ${formatMoney(m.revenue)} · ${m.documents} documentos`}>
          <span className="text-[10px] text-muted opacity-0 group-hover:opacity-100">{formatMoney(m.revenue)}</span>
          <span className="w-full max-w-10 rounded-t bg-primary" style={{ height: `${max ? (Number(m.revenue) / max) * 85 : 0}%` }} />
          <span className="text-[10px] text-muted">{monthLabel(m.month)}</span>
        </div>
      ))}
    </div>
  )
}

/** Analysis to decide: sales, customers, products and margins, waste, commercial funnel and collection. */
export default function AnalyticsPage() {
  const today = todayInput()
  const [start, setStart] = useState(`${today.slice(0, 4)}-01-01`)
  const [end, setEnd] = useState(today)
  const { data, isLoading, error } = useAnalytics(start, end)

  return (
    <>
      <PageHeader title="Análisis" />
      <div className="mb-4 grid max-w-md grid-cols-2 gap-3">
        <Field label="Desde"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="Hasta"><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
      </div>
      <p className="mb-4 text-xs text-muted">
        Cuentan solo los documentos vigentes (ni anulados, ni convertidos, ni rectificados), por fecha de operación.
        Ventas = base + compensación REAGP. Por eso un Recibo REAGP suma algo más de lo que cobras: incluye la retención
        de IRPF, que es tu impuesto adelantado por el cliente.
      </p>
      <ErrorMessage error={error} />
      {isLoading || !data ? <Spinner /> : (
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Ventas" value={formatMoney(data.revenue)} note={`${data.documents} documentos`} />
            <Stat label="Kilos vendidos" value={`${num(data.kilos)} kg`}
              note={data.avg_price_per_kg ? `${formatMoney(data.avg_price_per_kg)}/kg de media` : undefined} />
            <Stat label="Días medios de cobro" value={data.avg_days_to_pay ? num(data.avg_days_to_pay) : '—'}
              note="De emisión a último cobro" />
            <Stat label="Conversión a cliente" value={pct(data.conversion_rate)}
              note={data.avg_days_to_customer ? `${num(data.avg_days_to_customer)} días de media hasta cliente` : undefined} />
          </div>

          <Section title="Ventas por mes"><MonthColumns months={data.by_month} /></Section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Clientes que más compran"
              note={`Tus principales clientes suman el ${pct(data.concentration)} de las ventas: cuanto más alto, más dependes de pocos.`}>
              <Bars rows={data.top_customers.map((c) => ({
                label: c.company_id ? <Link to={`/crm/empresas/${c.company_id}`} className="hover:underline">{c.name}</Link> : c.name,
                value: Number(c.revenue), text: formatMoney(c.revenue),
                detail: `${pct(c.share)} · ${c.documents} documentos${c.avg_days_to_pay ? ` · paga en ${num(c.avg_days_to_pay)} días` : ''}`,
              }))} />
            </Section>
            <Section title="Ventas por tipo de cliente">
              <Bars rows={data.by_customer_type.map((g) => ({
                label: <span className="capitalize">{g.label}</span>, value: Number(g.revenue), text: formatMoney(g.revenue),
                detail: `${g.documents} documentos`,
              }))} />
            </Section>
          </div>

          <Section title="Productos" note="Margen = (base − coste del lote) / base, solo en las líneas cuyo pedido tiene lote asignado.">
            {data.by_product.length === 0 ? <p className="text-sm text-muted">Sin ventas en este periodo.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-muted">
                    <tr><th className="p-2">Producto</th><th className="p-2 text-right">Kilos</th><th className="p-2 text-right">Base</th>
                      <th className="p-2 text-right">€/kg</th><th className="p-2 text-right">Coste</th><th className="p-2 text-right">Margen</th></tr>
                  </thead>
                  <tbody>
                    {data.by_product.map((p) => (
                      <tr key={p.product} className="border-t border-border">
                        <td className="p-2">{p.product}</td>
                        <td className="p-2 text-right tabular-nums">{num(p.kilos)}</td>
                        <td className="p-2 text-right tabular-nums">{formatMoney(p.base)}</td>
                        <td className="p-2 text-right tabular-nums">{p.avg_price_per_kg ? formatMoney(p.avg_price_per_kg) : '—'}</td>
                        <td className="p-2 text-right tabular-nums">{p.cost ? formatMoney(p.cost) : '—'}</td>
                        <td className="p-2 text-right tabular-nums">{pct(p.margin)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Embudo comercial" note="Empresas y particulares que llegaron a cada estado en el periodo.">
              <Bars rows={data.funnel.map((f) => ({ label: f.status, value: f.count, text: String(f.count) }))} />
            </Section>
            <Section title="Mermas y bajas de stock" note="Valoradas al coste del lote.">
              <Bars rows={data.waste.map((w) => ({
                label: <span className="capitalize">{w.reason}</span>, value: Number(w.cost), text: formatMoney(w.cost),
                detail: `${num(w.quantity)} kg`,
              }))} />
            </Section>
          </div>
        </div>
      )}
    </>
  )
}
