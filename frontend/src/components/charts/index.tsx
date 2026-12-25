/** Charts follow the design system: one hue for one measure, two checked colours for two, and a table behind every chart. */
import { BarChart3, Table2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Bar, BarChart, CartesianGrid, LabelList, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button, Card, Empty, Table } from '@/components/ui'
import { human } from '@/lib/format'
import type { Count } from '@/lib/types'

const tick = { fill: 'var(--muted-foreground)', fontSize: 13 }
const tip = { contentStyle: { background: 'var(--card)', border: '1px solid var(--border)', borderRadius: 8, color: 'var(--foreground)' }, labelStyle: { fontWeight: 700 }, itemStyle: { color: 'var(--foreground)' }, cursor: { fill: 'var(--muted)', stroke: 'var(--input)' } }

/** Dates arrive as local days of the organization, so they are read without a time zone shift. */
export function day(v: string, step = 'day') {
  const d = new Date(`${v.slice(0, 19)}Z`), u = { timeZone: 'UTC' } as const
  return step === 'hour' ? d.toLocaleTimeString('en-GB', { ...u, hour: '2-digit', minute: '2-digit' }) : step === 'month' ? d.toLocaleDateString('en-GB', { ...u, month: 'short', year: '2-digit' }) : d.toLocaleDateString('en-GB', { ...u, day: 'numeric', month: 'short' })
}

export function ChartCard({ title, head, rows, empty, children, note }: { title: string; head: string[]; rows: (string | number)[][]; empty?: boolean; note?: string; children: ReactNode }) {
  const [table, setTable] = useState(false)
  return <Card title={title} action={!empty && <Button variant="ghost" size="icon" aria-pressed={table} aria-label={table ? `Show ${title} as a chart` : `Show ${title} as a table`} onClick={() => setTable(!table)}>{table ? <BarChart3 /> : <Table2 />}</Button>}>
    {empty ? <Empty title="No data for this period" text="Try a longer period." /> : table ? <div className="max-h-64 overflow-y-auto"><Table label={title} min={240} head={head}>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</Table></div> : children}
    {note && <p className="mt-2 text-sm text-muted-foreground">{note}</p>}</Card>
}
const Legend = ({ items }: { items: [string, string][] }) => <div className="mb-2 flex flex-wrap gap-4 text-sm">{items.map(([n, c]) => <span key={n} className="flex items-center gap-2"><span aria-hidden className="h-[3px] w-4 rounded" style={{ background: c }} />{n}</span>)}</div>

type Series = { key: string; name: string; color: string }
export function Lines({ data, series, x, unit = '', domain, target, label, format }: { data: Record<string, unknown>[]; series: Series[]; x: string; unit?: string; domain?: [number, number]; target?: number; label: string; format?: (n: number) => string }) {
  const f = format ?? ((n: number) => `${n}${unit}`)
  return <div role="img" aria-label={label}>{series.length > 1 && <Legend items={series.map((s) => [s.name, s.color])} />}<ResponsiveContainer width="100%" height={220}><LineChart data={data} margin={{ top: 8, right: 12, left: -8, bottom: 0 }}>
    <CartesianGrid vertical={false} stroke="var(--border)" /><XAxis dataKey={x} tick={tick} tickLine={false} axisLine={false} minTickGap={28} /><YAxis tick={tick} tickLine={false} axisLine={false} allowDecimals={false} domain={domain} tickFormatter={f} width={56} />
    <Tooltip {...tip} formatter={(v) => f(Number(v))} />{target !== undefined && <ReferenceLine y={target} stroke="var(--muted-foreground)" strokeDasharray="5 5" label={{ value: `Target ${f(target)}`, position: 'insideBottomRight', fill: 'var(--muted-foreground)', fontSize: 13 }} />}
    {series.map((s) => <Line key={s.key} dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2.5} dot={data.length < 3} activeDot={{ r: 5 }} connectNulls isAnimationActive={false} />)}</LineChart></ResponsiveContainer></div>
}
/** Sideways bars keep long names readable. */
export function Bars({ data, label, format = String, max = 8 }: { data: Count[]; label: string; format?: (n: number) => string; max?: number }) {
  const rows = data.slice(0, max).map((d) => ({ ...d, name: human(d.name) }))
  return <div role="img" aria-label={label}><ResponsiveContainer width="100%" height={Math.max(120, rows.length * 38 + 8)}><BarChart data={rows} layout="vertical" margin={{ top: 0, right: 56, left: 0, bottom: 0 }} barCategoryGap={10}>
    <XAxis type="number" hide /><YAxis type="category" dataKey="name" tick={{ ...tick, fill: 'var(--foreground)' }} tickLine={false} axisLine={false} width={128} /><Tooltip {...tip} formatter={(v) => format(Number(v))} />
    <Bar dataKey="value" name="Value" fill="var(--chart-1)" radius={[0, 4, 4, 0]} maxBarSize={18} isAnimationActive={false}><LabelList dataKey="value" position="right" formatter={(v) => format(Number(v))} fill="var(--foreground)" fontSize={13} /></Bar></BarChart></ResponsiveContainer></div>
}
export const two: Series[] = [{ key: 'created', name: 'Created', color: 'var(--chart-2)' }, { key: 'resolved', name: 'Resolved', color: 'var(--chart-1)' }]
