import { Download, Filter, PanelRightClose, Search, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { nextClock, Priority, SlaBadge, StatusBadge } from '@/components/tickets/bits'
import { TicketNav } from '@/components/tickets/TicketNav'
import { NewTicket } from '@/components/tickets/NewTicket'
import { Badge, Button, Card, Empty, Input, PageHead, Pager, Query, Select, Table, Tabs } from '@/components/ui'
import { useSession } from '@/context/session'
import { useAction, useDebounced, useFilters, useGet, useOptions, useTitle } from '@/hooks'
import { api, download, qs } from '@/lib/api'
import { cn } from '@/lib/cn'
import { ago, dateTime, human } from '@/lib/format'
import type { Page, Ticket, TicketRow } from '@/lib/types'

export const STATUSES = ['new', 'open', 'in_progress', 'pending_customer', 'pending_third_party', 'resolved', 'closed'], PRIORITIES = ['urgent', 'high', 'medium', 'low']
type View = 'all' | 'mine' | 'unassigned' | 'open' | 'breached' | 'at_risk' | 'escalated'

export default function Tickets({ mode = 'all' }: { mode?: 'all' | 'queue' | 'requests' }) {
  const title = { all: 'All tickets', queue: 'My queue', requests: 'Service requests' }[mode]
  useTitle(title)
  const f = useFilters(), { can } = useSession(), o = useOptions()
  const [text, setText] = useState(f.get('q')), [picked, setPicked] = useState<string[]>([]), [peek, setPeek] = useState<string | null>(null), [creating, setCreating] = useState(false), [more, setMore] = useState(false)
  const term = useDebounced(text)
  const inUrl = f.get('q')
  useEffect(() => { if (term !== inUrl) f.set({ q: term }) /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [term])
  useEffect(() => { setText(inUrl) }, [inUrl])
  const view = (f.get('view') || (mode === 'queue' ? 'mine' : 'all')) as View, sort = f.get('sort') || (mode === 'queue' ? 'due_at' : '-created_at')
  const filters = { q: f.get('q'), view, status: f.all('status'), priority: f.all('priority'), type: mode === 'requests' ? 'service_request' : f.get('type'), category_id: f.get('category_id'), team_id: f.get('team_id'), agent_id: f.get('agent_id'), tag: f.get('tag'), sort }
  const q = useGet<Page<TicketRow>>(`/tickets${qs({ ...filters, page: f.page, page_size: 25 })}`, { refetchInterval: 60_000 })
  const counts = useGet<Record<string, number>>('/tickets/counts', { refetchInterval: 60_000 })
  useEffect(() => setPicked([]), [q.data])
  const bulk = useAction((b: object) => api.post<{ updated: number; failed: { reason: string }[] }>('/tickets/bulk', { ids: picked, ...b }), { done: (r) => `${r.updated} updated${r.failed.length ? `, ${r.failed.length} not changed: ${r.failed[0].reason}` : ''}` })
  const save = useAction(() => download(`/tickets/export${qs(filters)}`, 'tickets.csv'), { done: 'Export downloaded' })
  const views: [View, string][] = mode === 'queue' ? [['mine', 'Assigned to me'], ['unassigned', 'Unassigned'], ['at_risk', 'At risk'], ['breached', 'Missed SLA'], ['escalated', 'Escalated']] : [['all', 'All'], ['open', 'Open'], ['unassigned', 'Unassigned'], ['at_risk', 'At risk'], ['breached', 'Missed SLA'], ['escalated', 'Escalated']]
  const active = f.all('status').length + f.all('priority').length + ['type', 'category_id', 'team_id', 'agent_id', 'tag'].filter((k) => f.get(k)).length
  const pick = (k: string, label: string, items: { id: string; name: string }[] = []) => <Select aria-label={label} value={f.get(k)} onChange={(e) => f.set({ [k]: e.target.value })} className={cn('w-auto max-w-52', f.get(k) && 'border-accent font-semibold')}><option value="">{label}: any</option>{items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>
  const named = (xs: string[]) => xs.map((x) => ({ id: x, name: human(x) }))

  return <><TicketNav /><PageHead title={title}>{can('ticket.export') && <Button busy={save.isPending} onClick={() => save.mutate()}><Download aria-hidden />Export CSV</Button>}{can('ticket.create') && <Button variant="primary" onClick={() => setCreating(true)}>{mode === 'requests' ? 'New request' : 'New ticket'}</Button>}</PageHead>
    <Tabs label="Views" value={view} onChange={(v) => f.set({ view: v })} tabs={views.map(([k, l]) => [k, <span key={k} className="flex items-center gap-2">{l}{mode !== 'requests' && counts.data?.[k] !== undefined && <span className="rounded bg-muted px-1.5 text-sm">{counts.data[k]}</span>}</span>])} />
    <div className="my-4 flex flex-wrap items-center gap-2">
      <div className="relative min-w-52 flex-1"><Search className="pointer-events-none absolute top-1/2 left-3 size-[18px] -translate-y-1/2 text-muted-foreground" aria-hidden /><Input type="search" className="pl-10" aria-label="Search tickets" placeholder="Search by words or SIQ number" value={text} onChange={(e) => setText(e.target.value)} /></div>
      <Button className="md:hidden" aria-expanded={more} onClick={() => setMore(!more)}><Filter aria-hidden />Filters{active > 0 && ` (${active})`}</Button>
      <div className={cn('flex-wrap items-center gap-2 md:flex', more ? 'flex' : 'hidden')}>{pick('status', 'Status', named(STATUSES))}{pick('priority', 'Priority', named(PRIORITIES))}{mode === 'all' && pick('type', 'Type', named(['incident', 'service_request', 'problem', 'change_request']))}{pick('category_id', 'Category', o.data?.categories)}{pick('team_id', 'Team', o.data?.teams)}{mode !== 'queue' && pick('agent_id', 'Agent', o.data?.agents)}{pick('tag', 'Tag', o.data?.tags.map((t) => ({ id: t, name: t })))}
        <Select aria-label="Sort" className="w-auto" value={sort} onChange={(e) => f.set({ sort: e.target.value })}><option value="-created_at">Newest first</option><option value="created_at">Oldest first</option><option value="due_at">Due soonest</option><option value="priority">Highest priority</option><option value="-updated_at">Recently updated</option><option value="status">Status</option></Select>
        {active > 0 && <Button variant="ghost" onClick={() => f.set({ status: null, priority: null, type: null, category_id: null, team_id: null, agent_id: null, tag: null })}><X aria-hidden />Clear filters</Button>}</div></div>
    {picked.length > 0 && <div role="region" aria-label="Bulk actions" className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-accent bg-accent-soft p-2 pl-4 text-accent-ink"><strong>{picked.length} selected</strong>
      <Select aria-label="Set status" className="w-auto text-foreground" value="" disabled={bulk.isPending} onChange={(e) => bulk.mutate({ status: e.target.value })}><option value="">Set status</option>{STATUSES.slice(1).map((s) => <option key={s} value={s}>{human(s)}</option>)}</Select>
      <Select aria-label="Set priority" className="w-auto text-foreground" value="" disabled={bulk.isPending} onChange={(e) => bulk.mutate({ priority: e.target.value })}><option value="">Set priority</option>{PRIORITIES.map((s) => <option key={s} value={s}>{human(s)}</option>)}</Select>
      {can('ticket.assign') && <Select aria-label="Assign to" className="w-auto text-foreground" value="" disabled={bulk.isPending} onChange={(e) => bulk.mutate({ assign: { agent_id: e.target.value } })}><option value="">Assign to</option>{o.data?.agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select>}
      <Button variant="ghost" onClick={() => setPicked([])}>Clear selection</Button></div>}
    <div className="flex items-start gap-4"><Card flush className="flex-1"><Query q={q} rows={10} empty={(d) => !d.items.length && <Empty title="No tickets match" text={active || term ? 'Remove a filter or search for something else.' : 'New tickets will show up here.'} />}>{(d) => <>
      <Table label={title} min={peek ? 560 : 860} head={[<input key="all" type="checkbox" className="size-5 align-middle accent-[var(--accent)]" aria-label="Select all on this page" checked={picked.length === d.items.length} onChange={(e) => setPicked(e.target.checked ? d.items.map((t) => t.id) : [])} />, 'Ticket', 'Priority', 'Status', 'SLA', ...(peek ? [] : ['Customer', 'Agent'])]}>
        {d.items.map((t) => { const c = nextClock(t); return <tr key={t.id} onClick={(e) => { if (!(e.target as HTMLElement).closest('a,input,button') && window.innerWidth >= 1280) setPeek(t.id) }} className={cn('transition-colors hover:bg-muted/60 xl:cursor-pointer', peek === t.id && 'bg-accent-soft hover:bg-accent-soft')}>
          <td className="w-10"><input type="checkbox" className="size-5 align-middle accent-[var(--accent)]" aria-label={`Select ${t.ref}`} checked={picked.includes(t.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, t.id] : picked.filter((x) => x !== t.id))} /></td>
          <td className="max-w-72 2xl:max-w-96"><Link to={`/tickets/${t.id}`} className="block hover:underline"><span className="block truncate font-semibold">{t.subject}</span><span className="block truncate text-sm text-muted-foreground">{t.ref}{t.category && `, ${t.category.name}`}{t.is_escalated && ', escalated'}, updated {ago(t.updated_at)}</span></Link></td>
          <td><Priority value={t.priority} /></td><td><StatusBadge status={t.status} /></td><td className="whitespace-nowrap">{c ? <SlaBadge sla={c} /> : 'No SLA'}</td>
          {!peek && <><td className="max-w-36 truncate 2xl:max-w-48">{t.customer?.name ?? 'Internal'}</td><td className="max-w-36 truncate 2xl:max-w-48">{t.agent?.name ?? <span className="text-muted-foreground">Nobody yet</span>}</td></>}</tr> })}</Table>
      <Pager page={d.page} total={d.total} size={d.page_size} onPage={(page) => f.set({ page })} /></>}</Query></Card>
      {peek && <Peek id={peek} onClose={() => setPeek(null)} />}</div>
    {creating && <NewTicket type={mode === 'requests' ? 'service_request' : 'incident'} onClose={() => setCreating(false)} />}</>
}

/** The design system's detail panel: read a ticket without leaving the list. */
function Peek({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useGet<Ticket>(`/tickets/${id}`), { me } = useSession()
  const take = useAction((t: Ticket) => api.post(`/tickets/${id}/assign`, { agent_id: me!.membership!.id, team_id: t.team?.id ?? null }), { done: 'The ticket is yours' })
  return <aside aria-label="Ticket preview" className="sticky top-0 hidden w-[380px] shrink-0 rounded-lg border bg-card xl:block"><div className="flex items-center justify-between border-b py-1.5 pr-1.5 pl-4"><h2 className="font-bold">{q.data?.ref ?? 'Ticket'}</h2><Button variant="ghost" size="icon" aria-label="Close preview" onClick={onClose}><PanelRightClose /></Button></div>
    <Query q={q}>{(t) => <div className="grid gap-4 p-4"><h3 className="text-lg leading-snug font-bold">{t.subject}</h3><div className="flex flex-wrap gap-2"><StatusBadge status={t.status} /><Badge><Priority value={t.priority} /></Badge>{t.sla.map((s) => <SlaBadge key={s.metric} sla={s} />)}</div>
      <p className="line-clamp-[8] whitespace-pre-wrap">{t.description}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">{[['Customer', t.customer?.name ?? 'Internal'], ['Requester', t.requester?.name ?? 'Unknown'], ['Team', t.team?.name ?? 'None'], ['Agent', t.agent?.name ?? 'Nobody yet'], ['Created', dateTime(t.created_at)]].map(([a, b]) => <div key={a} className="contents"><dt className="text-muted-foreground">{a}</dt><dd className="text-right font-semibold">{b}</dd></div>)}</dl>
      <div className="flex flex-wrap gap-2"><Button asChild variant="primary" className="flex-1"><Link to={`/tickets/${t.id}`}>Open ticket</Link></Button>{t.can.update && t.agent?.id !== me?.membership?.id && !['resolved', 'closed'].includes(t.status) && <Button className="flex-1" busy={take.isPending} onClick={() => take.mutate(t)}>Take ticket</Button>}</div></div>}</Query></aside>
}
