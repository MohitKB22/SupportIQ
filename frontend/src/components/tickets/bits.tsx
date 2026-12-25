import { AlertOctagon, ArrowUp, CheckCircle2, Clock, Equal, Flame, ArrowDown, PauseCircle, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Badge, Table, type Tone } from '@/components/ui'
import { cn } from '@/lib/cn'
import { dateTime, duration, human } from '@/lib/format'
import type { Sla, TicketRow } from '@/lib/types'

const STATUS: Record<string, Tone> = { new: 'accent', open: 'accent', in_progress: 'accent', pending_customer: 'warn', pending_third_party: 'warn', resolved: 'ok', closed: 'neutral' }
export const StatusBadge = ({ status }: { status: string }) => <Badge tone={STATUS[status]}>{human(status)}</Badge>

const PRIORITY: Record<string, [LucideIcon, string]> = { urgent: [Flame, 'text-bad-ink font-bold'], high: [ArrowUp, 'text-warn-ink font-semibold'], medium: [Equal, ''], low: [ArrowDown, 'text-muted-foreground'] }
export function Priority({ value }: { value: string }) {
  const [I, c] = PRIORITY[value] ?? PRIORITY.medium
  return <span className={cn('inline-flex items-center gap-1.5 whitespace-nowrap', c)}><I className="size-4 shrink-0" aria-hidden />{human(value)}</span>
}

const SLA: Record<Sla['state'], [Tone, LucideIcon, string]> = { on_track: ['neutral', Clock, 'On track'], at_risk: ['warn', Clock, 'At risk'], breached: ['bad', AlertOctagon, 'Missed'], paused: ['neutral', PauseCircle, 'Paused'], met: ['ok', CheckCircle2, 'Met'] }
/** The remaining time is worked out by the server, including working hours and pauses. The page only refreshes it. */
export const slaText = (s: Sla) => s.completed_at ? (s.state === 'met' ? 'Met' : `Missed by ${duration(s.remaining_seconds)}`) : s.state === 'paused' ? `Paused, ${duration(s.remaining_seconds)} left` : s.remaining_seconds < 0 || s.state === 'breached' ? `${duration(s.remaining_seconds)} late` : `${duration(s.remaining_seconds)} left`
export function SlaBadge({ sla }: { sla: Sla }) {
  const [tone, I, label] = SLA[sla.state]
  return <Badge tone={tone} icon={I}><span className="sr-only">{label}: </span>{slaText(sla)}</Badge>
}
/** The clock that matters now: the first reply until someone answers, then the resolution. */
export const nextClock = (t: Pick<TicketRow, 'sla'>) => t.sla.find((s) => s.metric === 'response' && !s.completed_at) ?? t.sla.find((s) => s.metric === 'resolution')

export function TicketTable({ items, label, columns = ['customer', 'agent'] }: { items: TicketRow[]; label: string; columns?: ('customer' | 'agent' | 'created')[] }) {
  return <Table label={label} min={540} head={['Ticket', columns.includes('created') ? 'Created' : 'SLA', 'Priority', 'Status', ...(columns.includes('customer') ? ['Customer'] : []), ...(columns.includes('agent') ? ['Agent'] : [])]}>
    {items.map((t) => { const c = nextClock(t); return <tr key={t.id}><td className="max-w-64 2xl:max-w-80"><Link to={`/tickets/${t.id}`} className="block min-w-0 hover:underline"><span className="block truncate font-semibold">{t.subject}</span><span className="text-sm text-muted-foreground">{t.ref}</span></Link></td>
      <td className="whitespace-nowrap">{columns.includes('created') ? dateTime(t.created_at) : c ? <SlaBadge sla={c} /> : 'No SLA'}</td><td><Priority value={t.priority} /></td><td><StatusBadge status={t.status} /></td>{columns.includes('customer') && <td className="max-w-36 truncate 2xl:max-w-44">{t.customer?.name ?? 'None'}</td>}{columns.includes('agent') && <td className="max-w-36 truncate 2xl:max-w-44">{t.agent?.name ?? <span className="text-muted-foreground">Nobody yet</span>}</td>}</tr> })}</Table>
}
const SEV: Record<string, Tone> = { sev1: 'bad', sev2: 'warn', sev3: 'neutral', sev4: 'neutral' }
const SEVN: Record<string, string> = { sev1: 'SEV-1 Critical', sev2: 'SEV-2 High', sev3: 'SEV-3 Medium', sev4: 'SEV-4 Low' }
export const Severity = ({ value, short }: { value: string; short?: boolean }) => <Badge tone={SEV[value]} icon={value === 'sev1' ? AlertOctagon : undefined}>{short ? SEVN[value].slice(0, 5) : SEVN[value]}</Badge>
export const IncidentStatus = ({ value }: { value: string }) => <Badge tone={value === 'resolved' ? 'ok' : value === 'closed' ? 'neutral' : value === 'monitoring' ? 'accent' : 'warn'}>{human(value)}</Badge>
