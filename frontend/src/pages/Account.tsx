import { Check as Tick } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { noteLink } from '@/components/layout/Shell'
import { Button, Card, Empty, Field, Input, PageHead, Pager, Query, Select, Table } from '@/components/ui'
import { useSession } from '@/context/session'
import { useAction, useGet, useTitle } from '@/hooks'
import { api, qs } from '@/lib/api'
import { cn } from '@/lib/cn'
import { ago } from '@/lib/format'
import type { Note, Page } from '@/lib/types'

type Pref = { type: string; label: string; app: boolean; email: boolean }
export function NotificationsPage({ portal }: { portal?: boolean }) {
  useTitle('Notifications')
  const [page, setPage] = useState(1), [type, setType] = useState(''), [unread, setUnread] = useState(false), q = useGet<Page<Note> & { unread: number }>(`/notifications${qs({ page, type, unread })}`), p = useGet<{ email_configured: boolean; items: Pref[] }>('/notifications/preferences')
  const all = useAction(() => api.post('/notifications/read-all'), { done: 'All marked as read' }), read = useAction((id: string) => api.patch(`/notifications/${id}/read`)), put = useAction((x: Pref) => api.put('/notifications/preferences', { [x.type]: { app: x.app, email: x.email } }), { done: 'Preference saved' })
  return <><PageHead title="Notifications"><Select aria-label="Type" className="w-auto" value={type} onChange={(e) => { setType(e.target.value); setPage(1) }}><option value="">Type: any</option>{p.data?.items.map((x) => <option key={x.type} value={x.type}>{x.label}</option>)}</Select><Button aria-pressed={unread} className={cn(unread && 'border-accent bg-accent-soft text-accent-ink')} onClick={() => { setUnread(!unread); setPage(1) }}>Unread only</Button>{!!q.data?.unread && <Button busy={all.isPending} onClick={() => all.mutate()}><Tick aria-hidden />Mark all as read</Button>}</PageHead>
    <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_440px]"><Card flush><Query q={q} empty={(d) => !d.items.length && <Empty title="No notifications" text={unread ? 'You are up to date.' : undefined} />}>{(d) => <><ul className="divide-y">{d.items.map((n) => <li key={n.id} className={cn('flex items-start gap-3 p-4', !n.is_read && 'bg-accent-soft/60')}><div className="min-w-0 flex-1"><Link to={noteLink(n, portal)} onClick={() => { if (!n.is_read) read.mutate(n.id) }} className={cn('hover:underline', !n.is_read && 'font-bold')}>{!n.is_read && <span className="sr-only">Unread. </span>}{n.title}</Link><p className="text-muted-foreground">{n.message}</p><p className="text-sm text-muted-foreground">{ago(n.created_at)}</p></div>{!n.is_read && <Button variant="ghost" size="icon" aria-label={`Mark “${n.title}” as read`} onClick={() => read.mutate(n.id)}><Tick /></Button>}</li>)}</ul><Pager page={d.page} total={d.total} size={d.page_size} onPage={setPage} /></>}</Query></Card>
      <Card title="Preferences" flush><Query q={p}>{(d) => <><Table label="Notification preferences" min={300} head={['Tell me about', 'In app', 'Email']}>{d.items.map((x) => <tr key={x.type}><td>{x.label}</td>{(['app', 'email'] as const).map((k) => <td key={k}><input type="checkbox" className="size-5 align-middle accent-[var(--accent)]" aria-label={`${x.label}, ${k === 'app' ? 'in app' : 'by email'}`} checked={x[k]} disabled={put.isPending} onChange={() => put.mutate({ ...x, [k]: !x[k] })} /></td>)}</tr>)}</Table>{!d.email_configured && <p className="border-t p-4 text-sm text-muted-foreground">Email is not set up on this server yet, so only in-app notifications arrive.</p>}</>}</Query></Card></div></>
}
export function Profile() {
  useTitle('Profile')
  const { me, reload } = useSession(), [name, setName] = useState(me!.user.full_name), [p, setP] = useState({ current_password: '', new_password: '' })
  const save = useAction(() => api.patch('/auth/profile', { full_name: name }), { done: 'Name saved', then: () => void reload() }), pw = useAction(() => api.post('/auth/change-password', p), { done: 'Password changed. Other devices were signed out.', then: () => setP({ current_password: '', new_password: '' }) })
  return <div className="max-w-xl"><PageHead title="Profile" sub={me!.user.email} /><div className="grid gap-5"><Card title="Your name"><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}><Field label="Full name">{(a) => <Input required minLength={2} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} {...a} />}</Field><div><Button type="submit" variant="primary" busy={save.isPending}>Save name</Button></div></form></Card>
    <Card title="Password"><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); pw.mutate() }}><Field label="Current password">{(a) => <Input type="password" required autoComplete="current-password" value={p.current_password} onChange={(e) => setP({ ...p, current_password: e.target.value })} {...a} />}</Field><Field label="New password" hint="At least 10 characters, with letters and a number or symbol">{(a) => <Input type="password" required minLength={10} autoComplete="new-password" value={p.new_password} onChange={(e) => setP({ ...p, new_password: e.target.value })} {...a} />}</Field><div><Button type="submit" variant="primary" busy={pw.isPending}>Change password</Button></div></form></Card></div></div>
}
export function Help() {
  useTitle('Help center')
  const parts: [string, string][] = [['Take a ticket', 'Open a ticket and choose Take ticket, or select several in the list and assign them together.'], ['Reply or write a note', 'Reply to customer is sent to the customer. Internal note has a dashed orange border and is only for your team. Write @Full Name in a note to notify a colleague.'], ['Read the SLA label', 'It shows the time left, worked out from the policy’s hours. The clock stops while a ticket is Pending customer or Pending third party.'], ['Use AI suggestions', 'Accept or reject each prediction on the ticket page. Labels show whether advice comes from the ticket, an article, a past ticket, or is only an idea.'], ['Merge duplicates', 'Open the duplicate, choose More actions, then Merge into another ticket.'], ['Search from anywhere', 'Press Ctrl K, or Cmd K on a Mac. A number such as SIQ-1001 goes straight to that ticket.']]
  return <><PageHead title="Help center"><Button asChild><Link to="/knowledge">Open the knowledge base</Link></Button></PageHead><div className="grid gap-4 md:grid-cols-2">{parts.map(([t, x]) => <Card key={t} title={t}><p>{x}</p></Card>)}</div></>
}
