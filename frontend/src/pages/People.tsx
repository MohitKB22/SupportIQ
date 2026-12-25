import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { InviteDialog } from '@/components/InviteDialog'
import { TicketTable } from '@/components/tickets/bits'
import { Badge, Button, Card, Check, Dialog, Empty, Field, Input, PageHead, Query, Select, Table, Tabs } from '@/components/ui'
import { useSession } from '@/context/session'
import { useAction, useGet, useOptions, useTitle } from '@/hooks'
import { api } from '@/lib/api'
import { duration, human, num } from '@/lib/format'
import type { Agent, Ref, TicketRow } from '@/lib/types'

export default function Agents() {
  useTitle('Support agents')
  const { can } = useSession(), [invite, setInvite] = useState(false), q = useGet<{ items: Agent[] }>('/agents')
  return <><PageHead title="Support agents" sub="Numbers cover the last 30 days">{can('user.manage') && <Button variant="primary" onClick={() => setInvite(true)}>Invite agent</Button>}</PageHead>
    <Card flush><Query q={q} empty={(d) => !d.items.length && <Empty title="No agents yet" />}>{(d) => <Table label="Support agents" min={980} head={['Agent', 'Teams', 'Open', 'Resolved', 'First response', 'Resolution', 'SLA', 'Rating']}>{d.items.map((a) => <tr key={a.id} className="hover:bg-muted/60"><td><Link to={`/agents/${a.id}`} className="font-semibold hover:underline">{a.name}</Link><span className="block text-sm text-muted-foreground">{human(a.role)}{a.status !== 'active' && `, ${a.status}`}</span></td><td className="max-w-56 truncate">{a.teams?.map((t) => t.name).join(', ') || 'None'}</td><td>{a.open}</td><td>{a.resolved}</td><td className="whitespace-nowrap">{duration(a.response)}</td><td className="whitespace-nowrap">{duration(a.resolution)}</td><td>{num(a.sla, '%')}</td><td>{num(a.csat)}</td></tr>)}</Table>}</Query></Card>{invite && <InviteDialog onClose={() => setInvite(false)} />}</>
}

export const Stats = ({ items }: { items: [string, string][] }) => <dl className="mb-4 grid grid-cols-2 overflow-hidden rounded-lg border bg-border md:grid-cols-3 xl:grid-cols-6" style={{ gap: 1 }}>{items.map(([k, v]) => <div key={k} className="bg-card p-4"><dt className="text-sm font-semibold text-muted-foreground">{k}</dt><dd className="mt-1 text-xl font-extrabold">{v}</dd></div>)}</dl>

export function AgentPage() {
  const { id } = useParams(), [tab, setTab] = useState<'open' | 'done'>('open'), q = useGet<Agent & { open_tickets: TicketRow[]; resolved_tickets: TicketRow[] }>(`/agents/${id}`)
  useTitle(q.data?.name ?? 'Agent')
  return <Query q={q} rows={8}>{(a) => <><PageHead title={a.name} sub={`${human(a.role)}${a.teams?.length ? ` in ${a.teams.map((t) => t.name).join(', ')}` : ''}. Numbers cover the last 30 days.`}>{a.status !== 'active' && <Badge tone="warn">{human(a.status)}</Badge>}</PageHead>
    <Stats items={[['Assigned', num(a.assigned)], ['Resolved', num(a.resolved)], ['First response', duration(a.response)], ['Resolution', duration(a.resolution)], ['SLA compliance', num(a.sla, '%')], ['Satisfaction', a.csat ? `${a.csat} of 5` : 'No ratings']]} />
    <Card flush><div className="px-2 pt-1"><Tabs label="Agent tickets" value={tab} onChange={setTab} tabs={[['open', `Open (${a.open})`], ['done', 'Resolution history']]} /></div>{(tab === 'open' ? a.open_tickets : a.resolved_tickets).length ? <TicketTable label="Tickets" items={tab === 'open' ? a.open_tickets : a.resolved_tickets} columns={['customer']} /> : <Empty title={tab === 'open' ? 'No open tickets you can see' : 'Nothing resolved yet'} />}</Card></>}</Query>
}

type Team = { id: string; name: string; description: string | null; is_active: boolean; members: number; lead: Ref | null; open: number; unassigned: number; resolved: number }
type TeamFull = { id: string; name: string; description: string | null; is_active: boolean; team_lead_membership_id: string | null; members: Agent[]; sla: number | null; kpis: { open: number; unassigned: number; resolved: number; avg_response_seconds: number | null; avg_resolution_seconds: number | null } }
export function Teams() {
  useTitle('Teams')
  const { can } = useSession(), [box, setBox] = useState<'new' | null>(null), q = useGet<{ items: Team[] }>('/teams')
  return <><PageHead title="Teams" sub="Each team has its own ticket queue">{can('team.manage') && <Button variant="primary" onClick={() => setBox('new')}>Create team</Button>}</PageHead>
    <Card flush><Query q={q} empty={(d) => !d.items.length && <Empty title="No teams yet" text="Create a team to share a queue of tickets." />}>{(d) => <Table label="Teams" min={820} head={['Team', 'Leader', 'Members', 'Open', 'Unassigned', 'Resolved in 30 days', 'Queue']}>{d.items.map((t) => <tr key={t.id} className="hover:bg-muted/60"><td><Link className="font-semibold hover:underline" to={`/teams/${t.id}`}>{t.name}</Link><span className="block max-w-72 truncate text-sm text-muted-foreground">{t.is_active ? t.description : 'Inactive'}</span></td><td>{t.lead?.name ?? 'Nobody'}</td><td>{t.members}</td><td>{t.open}</td><td>{t.unassigned}</td><td>{t.resolved}</td><td><Link className="font-semibold text-accent hover:underline" to={`/tickets?view=open&team_id=${t.id}`}>Open queue</Link></td></tr>)}</Table>}</Query></Card>{box && <TeamForm onClose={() => setBox(null)} />}</>
}
function TeamForm({ t, onClose }: { t?: TeamFull; onClose: () => void }) {
  const o = useOptions(), [v, set] = useState({ name: t?.name ?? '', description: t?.description ?? '', lead: t?.team_lead_membership_id ?? '', is_active: t?.is_active ?? true })
  const save = useAction(() => { const b = { name: v.name, description: v.description || null, team_lead_membership_id: v.lead || null, is_active: v.is_active }; return t ? api.patch(`/teams/${t.id}`, b) : api.post('/teams', b) }, { done: 'Team saved', then: onClose })
  return <Dialog open onClose={onClose} title={t ? 'Edit team' : 'Create team'}><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}><Field label="Name">{(a) => <Input required minLength={2} autoFocus value={v.name} onChange={(e) => set({ ...v, name: e.target.value })} {...a} />}</Field><Field label="Description">{(a) => <Input maxLength={200} value={v.description} onChange={(e) => set({ ...v, description: e.target.value })} {...a} />}</Field><Field label="Team leader" hint="Gets escalations and SLA warnings">{(a) => <Select value={v.lead} onChange={(e) => set({ ...v, lead: e.target.value })} {...a}><option value="">Nobody</option>{o.data?.agents.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>}</Field>{t && <Check label="This team is active" checked={v.is_active} onChange={(e) => set({ ...v, is_active: e.target.checked })} />}<div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={save.isPending}>Save team</Button></div></form></Dialog>
}
export function TeamPage() {
  const { id } = useParams(), { can } = useSession(), [box, setBox] = useState<'edit' | 'members' | null>(null), q = useGet<TeamFull>(`/teams/${id}`)
  useTitle(q.data?.name ?? 'Team')
  return <Query q={q} rows={8}>{(t) => <><PageHead title={t.name} sub={t.description ?? undefined}>{!t.is_active && <Badge>Inactive</Badge>}<Button asChild><Link to={`/tickets?view=open&team_id=${t.id}`}>Open queue</Link></Button>{can('team.manage') && <><Button onClick={() => setBox('members')}>Change members</Button><Button onClick={() => setBox('edit')}>Edit team</Button></>}</PageHead>
    <Stats items={[['Open', num(t.kpis.open)], ['Unassigned', num(t.kpis.unassigned)], ['Resolved', num(t.kpis.resolved)], ['First response', duration(t.kpis.avg_response_seconds)], ['Resolution', duration(t.kpis.avg_resolution_seconds)], ['SLA compliance', num(t.sla, '%')]]} />
    <Card title="Members" flush>{t.members.length ? <Table label="Team members" min={640} head={['Name', 'Open', 'Resolved', 'First response', 'SLA', 'Rating']}>{t.members.map((m) => <tr key={m.id}><td><Link to={`/agents/${m.id}`} className="font-semibold hover:underline">{m.name}</Link>{m.id === t.team_lead_membership_id && <span className="text-sm text-muted-foreground"> (leader)</span>}</td><td>{m.open}</td><td>{m.resolved}</td><td>{duration(m.response)}</td><td>{num(m.sla, '%')}</td><td>{num(m.csat)}</td></tr>)}</Table> : <Empty title="No members yet" />}</Card>
    {box === 'edit' && <TeamForm t={t} onClose={() => setBox(null)} />}{box === 'members' && <Members t={t} onClose={() => setBox(null)} />}</>}</Query>
}
function Members({ t, onClose }: { t: TeamFull; onClose: () => void }) {
  const o = useOptions(), [ids, setIds] = useState(t.members.map((m) => m.id)), save = useAction(() => api.post(`/teams/${t.id}/members`, { membership_ids: ids }), { done: 'Members saved', then: onClose })
  return <Dialog open onClose={onClose} title={`Members of ${t.name}`}><div className="grid max-h-[50dvh] overflow-y-auto">{o.data?.agents.map((a) => <Check key={a.id} label={a.name} checked={ids.includes(a.id)} onChange={(e) => setIds(e.target.checked ? [...ids, a.id] : ids.filter((x) => x !== a.id))} />)}</div><div className="mt-4 flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={save.isPending} onClick={() => save.mutate()}>Save members</Button></div></Dialog>
}
