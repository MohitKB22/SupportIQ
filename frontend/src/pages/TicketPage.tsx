import { useQueryClient } from '@tanstack/react-query'
import { Archive, GitMerge, Link2, MoreHorizontal, RotateCcw, Star } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { AiPanel } from '@/components/tickets/AiPanel'
import { SlaBadge, StatusBadge } from '@/components/tickets/bits'
import { Conversation, ReplyBox } from '@/components/tickets/Conversation'
import { Badge, Button, Card, Confirm, Dialog, Empty, Field, Input, Menu, MenuItem, Query, Select, Tabs, Textarea } from '@/components/ui'
import { useSession } from '@/context/session'
import { useAction, useDebounced, useGet, useOptions, useSocket, useTitle } from '@/hooks'
import { api } from '@/lib/api'
import { dateTime, human } from '@/lib/format'
import type { Page, Ticket, TicketEvent, TicketRow } from '@/lib/types'
import { PRIORITIES } from './Tickets'

export default function TicketPage() {
  const { id } = useParams(), qc = useQueryClient()
  const q = useGet<Ticket>(`/tickets/${id}`, { refetchInterval: 60_000 })
  useTitle(q.data?.ref ?? 'Ticket')
  useSocket(`/ws/tickets/${id}`, () => void qc.invalidateQueries({ predicate: (x) => String(x.queryKey[0]).includes(id!) }))
  return <Query q={q} rows={8}>{(t) => <Workspace key={t.id} t={t} />}</Query>
}

function Workspace({ t }: { t: Ticket }) {
  const { me } = useSession(), go = useNavigate()
  const [tab, setTab] = useState<'talk' | 'history'>('talk'), [reply, setReply] = useState(''), [box, setBox] = useState<'merge' | 'link' | 'archive' | 'resolve' | 'edit' | null>(null)
  const done = ['resolved', 'closed'].includes(t.status), mine = t.agent?.id === me?.membership?.id, shut = () => setBox(null)
  const act = useAction(({ path, body }: { path: string; body?: object; text: string }) => api.post(`/tickets/${t.id}/${path}`, body))
  const arch = useAction(() => api.del(`/tickets/${t.id}`), { done: `${t.ref} was archived`, then: () => go('/tickets') })
  return <><div className="mb-5 flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><p className="text-muted-foreground">{t.ref}, {human(t.ticket_type).toLowerCase()} from {t.source}</p><h1 className="max-w-4xl text-2xl leading-tight font-extrabold tracking-tight [overflow-wrap:anywhere]">{t.subject}</h1>
    <div className="mt-2 flex flex-wrap items-center gap-2"><StatusBadge status={t.status} />{t.is_escalated && <Badge tone="bad">Escalated</Badge>}{t.csat?.rating && <Badge icon={Star}>Rated {t.csat.rating} of 5</Badge>}</div></div>
    <div className="flex flex-wrap gap-2">{t.can.update && !mine && !done && <Button busy={act.isPending} onClick={() => act.mutate({ path: 'assign', body: { agent_id: me!.membership!.id, team_id: t.team?.id ?? null }, text: '' })}>Take ticket</Button>}
      {t.can.update && !done && <Button variant="primary" onClick={() => setBox('resolve')}>Resolve</Button>}{t.status === 'resolved' && t.can.update && <><Button onClick={() => act.mutate({ path: 'reopen', text: '' })}><RotateCcw aria-hidden />Reopen</Button><Button variant="primary" onClick={() => act.mutate({ path: 'close', text: '' })}>Close ticket</Button></>}
      <Menu trigger={<Button size="icon" aria-label="More actions"><MoreHorizontal /></Button>}>{t.can.update && <MenuItem onSelect={() => setBox('edit')}>Edit subject and description</MenuItem>}{t.can.update && <MenuItem onSelect={() => setBox('link')}><Link2 />Link a related ticket</MenuItem>}{t.can.merge && t.status !== 'closed' && <MenuItem onSelect={() => setBox('merge')}><GitMerge />Merge into another ticket</MenuItem>}{t.can.delete && <MenuItem onSelect={() => setBox('archive')}><Archive />Archive</MenuItem>}{!t.can.update && !t.can.delete && <MenuItem disabled>No actions for your role</MenuItem>}</Menu></div></div>
    <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_380px]"><div className="grid min-w-0 gap-4"><Tabs label="Ticket sections" value={tab} onChange={setTab} tabs={[['talk', 'Conversation'], ['history', 'Activity history']]}>
      {tab === 'talk' ? <div className="grid gap-4"><Conversation ticket={t.id} description={t.description} author={t.requester?.name ?? 'Unknown'} at={t.created_at} />{t.status === 'closed' ? <Card><p className="text-muted-foreground">This ticket is closed. New replies are not possible.</p></Card> : t.can.update && <div id="reply"><ReplyBox ticket={t.id} text={reply} setText={setReply} /></div>}</div> : <History id={t.id} />}</Tabs></div>
      <div className="grid gap-4"><Card title="SLA"><ul className="grid gap-3">{t.sla.length ? t.sla.map((s) => <li key={s.metric} className="flex flex-wrap items-center justify-between gap-2"><span><strong>{s.metric === 'response' ? 'First response' : 'Resolution'}</strong><span className="block text-sm text-muted-foreground">Due {dateTime(s.due_at)}{s.business_hours && ', working hours'}</span></span><SlaBadge sla={s} /></li>) : <li className="text-muted-foreground">No SLA policy applies.</li>}</ul></Card>
        <Details t={t} />{t.can.ai && <AiPanel ticket={t.id} canUpdate={t.can.update} onDraft={(x) => { setTab('talk'); setReply(x); setTimeout(() => document.querySelector<HTMLTextAreaElement>('#reply textarea')?.focus(), 60) }} />}
        <Card title="Related tickets">{t.linked.length ? <ul className="grid gap-2.5">{t.linked.map((l) => <li key={l.id}><Link to={`/tickets/${l.id}`} className="font-semibold hover:underline">{l.ref}: {l.subject}</Link><span className="block text-sm text-muted-foreground">{{ related: 'Related', duplicate_of: 'This is a duplicate of it', has_duplicate: 'Duplicate of this ticket' }[l.kind]}, {human(l.status).toLowerCase()}</span></li>)}</ul> : <p className="text-muted-foreground">None linked.</p>}</Card></div></div>
    {box === 'resolve' && <Resolve id={t.id} onClose={shut} />}{(box === 'merge' || box === 'link') && <PickTicket t={t} kind={box} onClose={shut} />}{box === 'edit' && <Edit t={t} onClose={shut} />}
    <Confirm open={box === 'archive'} onClose={shut} title={`Archive ${t.ref}?`} text="It disappears from lists and reports. Its history is kept in the database." yes="Archive ticket" busy={arch.isPending} onYes={() => arch.mutate()} /></>
}

function Details({ t }: { t: Ticket }) {
  const o = useOptions(), { can } = useSession()
  const patch = useAction((b: object) => api.patch(`/tickets/${t.id}`, b), { done: 'Saved' }), assign = useAction((b: object) => api.post(`/tickets/${t.id}/assign`, b), { done: 'Saved' })
  const [tags, setTags] = useState(t.tags.join(', ')), [mins, setMins] = useState(String(t.custom_fields.handling_minutes ?? ''))
  const off = !t.can.update || patch.isPending
  const Row = ({ label, children }: { label: string; children: React.ReactNode }) => <div className="grid grid-cols-[104px_minmax(0,1fr)] items-center gap-2"><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0">{children}</dd></div>
  const sel = (label: string, value: string, items: { id: string; name: string }[], fn: (v: string) => void, none: string | null, disabled = off) => <Select aria-label={label} value={value} disabled={disabled} onChange={(e) => fn(e.target.value)}>{none !== null && <option value="">{none}</option>}{items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>
  const names = (xs: string[]) => xs.map((x) => ({ id: x, name: human(x) })), keep = (xs: { id: string; name: string }[] = [], cur: { id: string; name: string } | null) => (cur && !xs.some((x) => x.id === cur.id) ? [cur, ...xs] : xs)
  return <Card title="Details"><dl className="grid gap-2.5">
    {Row({ label: 'Status', children: sel('Status', t.status, names([t.status, ...t.allowed_statuses]), (status) => patch.mutate({ status }), null) })}
    {Row({ label: 'Priority', children: sel('Priority', t.priority, names(PRIORITIES), (priority) => patch.mutate({ priority }), null) })}
    {Row({ label: 'Agent', children: sel('Agent', t.agent?.id ?? '', keep(o.data?.agents, t.agent), (v) => assign.mutate({ agent_id: v || null, team_id: t.team?.id ?? null }), 'Nobody yet', !t.can.assign || assign.isPending) })}
    {Row({ label: 'Team', children: sel('Team', t.team?.id ?? '', keep(o.data?.teams, t.team), (v) => assign.mutate({ agent_id: t.agent?.id ?? null, team_id: v || null }), 'None', !t.can.assign || assign.isPending) })}
    {Row({ label: 'Category', children: sel('Category', t.category?.id ?? '', keep(o.data?.categories.filter((c) => c.is_active), t.category), (v) => patch.mutate({ category_id: v || null }), 'None') })}
    {Row({ label: 'Type', children: sel('Type', t.ticket_type, names(['incident', 'service_request', 'problem', 'change_request']), (ticket_type) => patch.mutate({ ticket_type }), null) })}
    {Row({ label: 'Tags', children: <form onSubmit={(e) => { e.preventDefault(); patch.mutate({ tags: tags.split(',').map((x) => x.trim()).filter(Boolean) }) }}><Input aria-label="Tags, separated by commas" value={tags} disabled={off} onChange={(e) => setTags(e.target.value)} onBlur={() => { if (tags !== t.tags.join(', ')) patch.mutate({ tags: tags.split(',').map((x) => x.trim()).filter(Boolean) }) }} /></form> })}
    {Row({ label: 'Time spent', children: <Input type="number" min={0} aria-label="Time spent in minutes" placeholder="Minutes" value={mins} disabled={off} onChange={(e) => setMins(e.target.value)} onBlur={() => { if (mins !== String(t.custom_fields.handling_minutes ?? '')) patch.mutate({ custom_fields: { handling_minutes: mins === '' ? null : Number(mins) } }) }} /> })}
    </dl><dl className="mt-3 grid gap-2.5 border-t pt-3">{Row({ label: 'Customer', children: t.customer ? can('customer.view') ? <Link className="font-semibold text-accent hover:underline" to={`/customers/${t.customer.id}`}>{t.customer.name}</Link> : t.customer.name : 'Internal' })}{Row({ label: 'Requester', children: <span className="font-semibold">{t.requester?.name ?? 'Unknown'}{t.contact && <span className="block truncate text-sm font-normal text-muted-foreground">{t.contact.email}</span>}</span> })}{Row({ label: 'Created', children: dateTime(t.created_at) })}{t.resolved_at && Row({ label: 'Resolved', children: dateTime(t.resolved_at) })}</dl></Card>
}

const SAY: Record<string, string> = { created: 'opened the ticket', assigned: 'assigned the ticket', reassigned: 'reassigned the ticket', resolved: 'resolved the ticket', closed: 'closed the ticket', reopened: 'reopened the ticket', escalated: 'escalated the ticket', archived: 'archived the ticket', sla_breached: 'missed an SLA deadline' }
function History({ id }: { id: string }) {
  const q = useGet<{ items: TicketEvent[] }>(`/tickets/${id}/events`), o = useOptions()
  const name = (v: unknown) => [...(o.data?.agents ?? []), ...(o.data?.teams ?? []), ...(o.data?.categories ?? [])].find((x) => x.id === v)?.name ?? (v === null || v === undefined || v === '' ? 'none' : /^[0-9a-f-]{36}$/.test(String(v)) ? 'unknown' : human(String(v)))
  function text(e: TicketEvent) {
    if (e.type === 'comment_added') return e.new?.visibility === 'internal' ? 'added an internal note' : 'replied'
    if (e.type === 'attachment_added') return `attached ${e.new?.name}`
    if (e.type === 'merged_into' || e.type === 'merged_in') return e.type === 'merged_into' ? `merged this into ${e.new?.ticket}` : `merged ${e.new?.ticket} into this`
    if (e.type === 'linked') return `linked ${e.new?.ticket}`
    if (e.type === 'sla_breached') return `missed the ${e.new?.metric} deadline`
    if (e.type === 'assigned' || e.type === 'reassigned') return `set the agent to ${name(e.new?.agent)} and the team to ${name(e.new?.team)}`
    if (SAY[e.type]) return SAY[e.type]
    const k = Object.keys(e.new ?? {})[0]
    if (!k || k === 'description') return 'edited the description'
    return `changed ${human(k.replace('_id', '')).toLowerCase()} from ${Array.isArray(e.old?.[k]) ? (e.old![k] as string[]).join(', ') || 'none' : name(e.old?.[k])} to ${Array.isArray(e.new?.[k]) ? (e.new![k] as string[]).join(', ') || 'none' : name(e.new?.[k])}`
  }
  return <Query q={q} empty={(d) => !d.items.length && <Empty title="No activity yet" />}>{(d) => <ol className="ml-2 border-l-2 pl-5">{[...d.items].reverse().map((e) => <li key={e.id} className="relative pb-5"><span aria-hidden className="absolute top-1.5 -left-[27px] size-3 rounded-full border-2 border-accent bg-card" /><span className="font-semibold">{e.actor ?? (e.meta.rule ? `Rule “${e.meta.rule}”` : e.meta.by === 'ai' ? 'AI' : 'SupportIQ')}</span> {text(e)}{e.meta.note ? <span className="mt-1 block max-w-[70ch] rounded-md bg-muted p-3 whitespace-pre-wrap">{String(e.meta.note)}</span> : null}{e.meta.reason ? <span className="block text-sm text-muted-foreground">{human(String(e.meta.reason))}</span> : null}<time className="block text-sm text-muted-foreground" dateTime={e.created_at}>{dateTime(e.created_at)}</time></li>)}</ol>}</Query>
}

function Resolve({ id, onClose }: { id: string; onClose: () => void }) {
  const [note, setNote] = useState('')
  const go = useAction(() => api.post(`/tickets/${id}/resolve`, { note: note.trim() || null }), { done: 'Ticket resolved', then: onClose })
  return <Dialog open onClose={onClose} title="Resolve ticket" description="Say what fixed it. This helps with similar tickets later. The customer does not see it."><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><Field label="Resolution">{(a) => <Textarea rows={4} autoFocus value={note} onChange={(e) => setNote(e.target.value)} {...a} />}</Field><div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={go.isPending}>Resolve ticket</Button></div></form></Dialog>
}
function Edit({ t, onClose }: { t: Ticket; onClose: () => void }) {
  const [s, setS] = useState(t.subject), [d, setD] = useState(t.description)
  const go = useAction(() => api.patch(`/tickets/${t.id}`, { subject: s, description: d }), { done: 'Saved', then: onClose })
  return <Dialog open wide onClose={onClose} title="Edit ticket"><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><Field label="Subject">{(a) => <Input required minLength={3} maxLength={300} value={s} onChange={(e) => setS(e.target.value)} {...a} />}</Field><Field label="Description">{(a) => <Textarea required rows={8} value={d} onChange={(e) => setD(e.target.value)} {...a} />}</Field><div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={go.isPending}>Save changes</Button></div></form></Dialog>
}
function PickTicket({ t, kind, onClose }: { t: Ticket; kind: 'merge' | 'link'; onClose: () => void }) {
  const [q, setQ] = useState(''), [to, setTo] = useState<TicketRow | null>(null), go = useNavigate()
  const term = useDebounced(q.trim()), r = useGet<Page<TicketRow>>(term.length > 1 ? `/tickets?q=${encodeURIComponent(term)}&page_size=6` : null)
  const run = useAction(() => (kind === 'merge' ? api.post(`/tickets/${t.id}/merge`, { into_ticket_id: to!.id }) : api.post(`/tickets/${t.id}/links`, { ticket_id: to!.id })), { done: kind === 'merge' ? 'Tickets merged' : 'Ticket linked', then: () => { onClose(); if (kind === 'merge') go(`/tickets/${to!.id}`) } })
  return <Dialog open onClose={onClose} title={kind === 'merge' ? `Merge ${t.ref} into another ticket` : 'Link a related ticket'} description={kind === 'merge' ? `Replies are copied to the other ticket and ${t.ref} is closed as a duplicate. Both histories are kept.` : undefined}><Field label="Find a ticket">{(a) => <Input type="search" autoFocus placeholder="SIQ number or words" value={q} onChange={(e) => { setQ(e.target.value); setTo(null) }} {...a} />}</Field>
    <ul className="my-3 grid gap-1">{r.data?.items.filter((x) => x.id !== t.id).map((x) => <li key={x.id}><button type="button" aria-pressed={to?.id === x.id} onClick={() => setTo(x)} className="w-full rounded-md border p-3 text-left hover:bg-muted aria-pressed:border-accent aria-pressed:bg-accent-soft"><span className="block truncate font-semibold">{x.subject}</span><span className="text-sm text-muted-foreground">{x.ref}, {human(x.status).toLowerCase()}</span></button></li>)}</ul>
    <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!to} busy={run.isPending} onClick={() => run.mutate()}>{kind === 'merge' ? 'Merge tickets' : 'Link ticket'}</Button></div></Dialog>
}
