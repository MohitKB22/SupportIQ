import { CheckCircle2, Gauge, Inbox, UserX, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ChartCard, day, Lines, two } from '@/components/charts'
import { PeriodPicker, usePeriod } from '@/components/PeriodPicker'
import { IncidentStatus, Severity, TicketTable } from '@/components/tickets/bits'
import { Card, Empty, PageHead, Query, Select } from '@/components/ui'
import { useSession } from '@/context/session'
import { useGet, useOptions, useTitle } from '@/hooks'
import { cn } from '@/lib/cn'
import { ago, num } from '@/lib/format'
import type { IncidentRow, TicketRow } from '@/lib/types'

type Dash = {
  period: { step: string }; kpis: Record<'open' | 'unassigned' | 'resolved' | 'late_now', number>; volume: { date: string; created: number; resolved: number }[]
  sla: { compliance: number | null; trend: { date: string; compliance: number | null; breaches: number }[] }; deadlines: TicketRow[]; mine: TicketRow[]; incidents: IncidentRow[]
  activity: { id: string; type: string; ref: string; ticket_id: string; subject: string; actor: string | null; at: string }[]
}
const VERB: Record<string, string> = { created: 'opened', assigned: 'assigned', reassigned: 'reassigned', comment_added: 'replied on', status_changed: 'updated', resolved: 'resolved', closed: 'closed', reopened: 'reopened', escalated: 'escalated', sla_breached: 'missed the SLA on', priority_changed: 'changed the priority of' }

/** Uses the organization's time zone, like every other time in the app. */
function greeting(timeZone?: string) { const h = Number(new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone }).format(new Date())); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening' }

export default function Overview() {
  useTitle('Dashboard')
  const { me } = useSession(), p = usePeriod(), o = useOptions()
  const q = useGet<Dash>(`/analytics/dashboard${p.query}`, { refetchInterval: 60_000 })
  return <><PageHead title={`${greeting(me?.organization?.timezone)}, ${me?.user.full_name.split(' ')[0]}`} sub="Here is what needs attention today"><Select aria-label="Team" className="w-auto" value={p.team} onChange={(e) => p.setTeam(e.target.value)}><option value="">All teams</option>{o.data?.teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select><PeriodPicker p={p} /></PageHead>
    <Query q={q} rows={10}>{(d) => <Body d={d} />}</Query></>
}

const more = (to: string, label: string) => <Link to={to} aria-label={label} className="flex min-h-11 items-center font-semibold text-accent hover:underline">View all</Link>
/** The short version. Every other chart is in Reports. */
function Body({ d }: { d: Dash }) {
  const { can } = useSession(), k = d.kpis, step = d.period.step
  const tiles: [string, string, LucideIcon, string, boolean?][] = [
    ['Open tickets', num(k.open), Inbox, '/tickets?view=open'], ['Unassigned', num(k.unassigned), UserX, '/tickets?view=unassigned', k.unassigned > 0], ['Missed SLA', num(k.late_now), Gauge, '/tickets?view=breached', k.late_now > 0], ['Resolved', num(k.resolved), CheckCircle2, '/analytics'],
  ]
  const vol = d.volume.map((v) => ({ ...v, day: day(v.date, step) })), sla = d.sla.trend.map((v) => ({ ...v, day: day(v.date, step) }))
  return <div className="grid grid-cols-1 gap-4">
    <section aria-label="Key numbers" className="grid grid-cols-2 overflow-hidden rounded-lg border bg-border md:grid-cols-4" style={{ gap: 1 }}>{tiles.map(([label, v, I, to, bad]) => <Link key={label} to={to} className="bg-card p-4 transition-colors hover:bg-muted focus-visible:relative">
      <span className="flex items-center gap-2 text-sm font-semibold text-muted-foreground"><I className="size-4 shrink-0" aria-hidden />{label}</span><span className={cn('mt-1 block text-2xl font-extrabold tabular-nums sm:text-[28px]', bad && 'text-bad-ink')}>{v}</span></Link>)}</section>
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
      <div className="grid grid-cols-1 gap-4"><Card title="Due next" flush action={more('/tickets?view=open&sort=due_at', 'View all tickets by deadline')}>{d.deadlines.length ? <TicketTable label="Tickets closest to the SLA deadline" items={d.deadlines.slice(0, 6)} columns={[]} /> : <Empty icon={CheckCircle2} title="No running deadlines" text="Every open ticket is paused or finished." />}</Card>
        <Card title="My tickets" flush action={more('/queue', 'View all my tickets')}>{d.mine.length ? <TicketTable label="My tickets" items={d.mine.slice(0, 5)} columns={['customer']} /> : <Empty title="Nothing is assigned to you" text="Take a ticket from the unassigned list." />}</Card></div>
      <div className="grid grid-cols-1 gap-4"><Card title="Critical incidents" flush action={can('incident.view') && more('/incidents', 'View all incidents')}>{d.incidents.length ? <ul className="divide-y">{d.incidents.slice(0, 3).map((i) => <li key={i.id} className="grid gap-1.5 px-4 py-3"><Link className="font-semibold hover:underline" to={`/incidents/${i.id}`}>{i.title}</Link><span className="flex flex-wrap gap-2"><Severity value={i.severity} /><IncidentStatus value={i.status} /></span></li>)}</ul> : <Empty icon={CheckCircle2} title="No critical incidents" />}</Card>
        <Card title="Recent activity" action={more('/tickets?sort=-updated_at', 'View all recently updated tickets')}>{d.activity.length ? <ul className="grid gap-3">{d.activity.slice(0, 6).map((a) => <li key={a.id} className="min-w-0"><span className="font-semibold">{a.actor ?? 'SupportIQ'}</span> {VERB[a.type] ?? 'updated'} <Link className="font-semibold text-accent hover:underline" to={`/tickets/${a.ticket_id}`}>{a.ref}</Link><span className="block truncate text-sm text-muted-foreground">{a.subject}, {ago(a.at)}</span></li>)}</ul> : <Empty title="Nothing has happened yet" />}</Card></div>
    </div>
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <ChartCard title="Tickets created and resolved" head={['Date', 'Created', 'Resolved']} rows={vol.map((v) => [v.day, v.created, v.resolved])} empty={!vol.some((v) => v.created || v.resolved)}><Lines data={vol} series={two} x="day" label="Tickets created and resolved over time" /></ChartCard>
      <ChartCard title={`SLA compliance${d.sla.compliance !== null ? `: ${d.sla.compliance}%` : ''}`} head={['Date', 'Compliance', 'Missed']} rows={sla.map((v) => [v.day, v.compliance === null ? 'None finished' : `${v.compliance}%`, v.breaches])} empty={!sla.some((v) => v.compliance !== null)}><Lines data={sla} series={[{ key: 'compliance', name: 'Compliance', color: 'var(--chart-1)' }]} x="day" unit="%" domain={[0, 100]} label="SLA compliance over time" /></ChartCard>
    </div></div>
}
