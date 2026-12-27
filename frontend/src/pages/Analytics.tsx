import type { ReactNode } from 'react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, ErrorMessage, Field, Input, PageHeader, Spinner } from '@/components/ui'
import { useAnalytics } from '@/lib/hooks'
import type { KilosRow } from '@/lib/types'
import { formatMoney, todayInput } from '@/lib/utils'

const pct = (v: string | null) => (v === null ? '—' : `${(Number(v) * 100).toLocaleString('es-ES', { maximumFractionDigits: 1 })} %`)
const num = (v: string | number, digits = 1) => Number(v).toLocaleString('es-ES', { maximumFractionDigits: digits })
/** Kilos with up to 3 decimals (truffle is sold by the gram); a dash when there are none. */
const kg = (v: string | number) => (Number(v) === 0 ? '—' : num(v, 3))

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

/** Name of the customer of a row, linked to its page when it has one. */
function Customer({ row }: { row: KilosRow }) {
  const to = row.company_id ? `/crm/empresas/${row.company_id}` : row.contact_id ? `/crm/contactos/${row.contact_id}` : null
  return to ? <Link to={to} className="hover:underline">{row.customer}</Link> : <>{row.customer}</>
}

/** The three figures of a row: sold, on order and both. */
function KilosCells({ row }: { row: Pick<KilosRow, 'sold' | 'ordered'> }) {
  return (
    <>
      <td className="p-2 text-right tabular-nums">{kg(row.sold)}</td>
      <td className="p-2 text-right tabular-nums">{kg(row.ordered)}</td>
      <td className="p-2 text-right font-semibold tabular-nums">{kg(Number(row.sold) + Number(row.ordered))}</td>
    </>
  )
}

/** Titled table of kilos; `children` are its rows. */
function KilosTable({ title, first, empty, children }: { title: string; first: string; empty: boolean; children: ReactNode }) {
  return (
    <Card className="flex flex-col gap-3">
      <h2 className="font-semibold">{title}</h2>
      {empty ? <p className="text-sm text-muted">Sin kilos en este periodo.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-muted">
              <tr>
                <th className="p-2">{first}</th><th className="p-2 text-right">Vendidos</th>
                <th className="p-2 text-right">En pedido</th><th className="p-2 text-right">Total</th>
              </tr>
            </thead>
            <tbody>{children}</tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

const rowKey = (r: KilosRow) => `${r.product}-${r.company_id}-${r.contact_id}-${r.customer}`

/** Analysis to decide: sales, collection, conversion and the kilos by product and customer. */
export default function AnalyticsPage() {
  const year = todayInput().slice(0, 4)
  const [start, setStart] = useState(`${year}-01-01`)
  // Until the end of the year, so the orders to be delivered in the next days are included
  const [end, setEnd] = useState(`${year}-12-31`)
  const { data, isLoading, error } = useAnalytics(start, end)

  return (
    <>
      <PageHeader title="Análisis" />
      <div className="mb-4 grid max-w-md grid-cols-2 gap-3">
        <Field label="Desde"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="Hasta"><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
      </div>
      <p className="mb-4 text-xs text-muted">
        Ventas: solo los documentos vigentes (ni anulados, ni convertidos, ni rectificados), por fecha de operación. Es la
        base + compensación REAGP, así que un Recibo REAGP suma algo más de lo que cobras: incluye la retención de IRPF, que
        es tu impuesto adelantado por el cliente.
      </p>
      <ErrorMessage error={error} />
      {isLoading ? <Spinner /> : data && (
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label="Ventas" value={formatMoney(data.revenue)} note={`${data.documents} documentos`} />
            <Stat label="Kilos vendidos" value={`${num(data.kilos.sold, 3)} kg`} />
            <Stat label="Kilos en pedido" value={`${num(data.kilos.ordered, 3)} kg`} note="Pedidos sin entregar" />
            <Stat label="Días medios de cobro" value={data.avg_days_to_pay ? num(data.avg_days_to_pay) : '—'}
              note="De emisión a último cobro" />
            <Stat label="Conversión a cliente" value={pct(data.conversion_rate)}
              note={data.avg_days_to_customer ? `${num(data.avg_days_to_customer)} días de media hasta cliente` : undefined} />
          </div>
          <p className="text-xs text-muted">
            Kilos vendidos: lo facturado, las hojas de entrega y los pedidos entregados. En pedido: los pedidos sin entregar ni
            facturar, por fecha de entrega (o de pedido, si no la tienen). Solo cuentan las líneas en kg.
          </p>
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <KilosTable title="Kilos por producto" first="Producto" empty={data.kilos.by_product.length === 0}>
              {data.kilos.by_product.map((r) => (
                <tr key={rowKey(r)} className="border-t border-border"><td className="p-2">{r.product}</td><KilosCells row={r} /></tr>
              ))}
            </KilosTable>
            <KilosTable title="Kilos por cliente" first="Cliente" empty={data.kilos.by_customer.length === 0}>
              {data.kilos.by_customer.map((r) => (
                <tr key={rowKey(r)} className="border-t border-border"><td className="p-2"><Customer row={r} /></td><KilosCells row={r} /></tr>
              ))}
            </KilosTable>
          </div>
          <KilosTable title="Kilos por producto y cliente" first="Producto y cliente" empty={data.kilos.by_product.length === 0}>
            {data.kilos.by_product.flatMap((p) => [
              <tr key={rowKey(p)} className="border-t border-border bg-primary-soft font-semibold"><td className="p-2">{p.product}</td><KilosCells row={p} /></tr>,
              ...data.kilos.by_product_customer.filter((r) => r.product === p.product).map((r) => (
                <tr key={rowKey(r)} className="border-t border-border"><td className="p-2 pl-6"><Customer row={r} /></td><KilosCells row={r} /></tr>
              )),
            ])}
          </KilosTable>
        </div>
      )}
    </>
  )
}
