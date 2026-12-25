import { useQueryClient } from '@tanstack/react-query'
import { BookOpen, CheckCircle2, Search, Star } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { z } from 'zod'
import { Conversation, ReplyBox } from '@/components/tickets/Conversation'
import { Button, Card, Empty, Field, Input, PageHead, Pager, Query, Select, Tabs, Textarea } from '@/components/ui'
import { useSession } from '@/context/session'
import { applyErrors, useAction, useDebounced, useFilters, useGet, useSocket, useTitle, useZodForm } from '@/hooks'
import { api, ApiError, qs } from '@/lib/api'
import { cn } from '@/lib/cn'
import { ago, dateTime, human } from '@/lib/format'
import type { Page, Ref } from '@/lib/types'
import { Prose, type Article } from '@/pages/Knowledge'

type T = { id: string; ref: string; subject: string; status: string; ticket_type: string; created_at: string; updated_at: string; description: string; category: string | null; can_reply: boolean; csat: { rating: number | null; feedback: string | null } | null }
/** Plain words for customers. Internal states such as third party delays read as progress. */
export const SAID: Record<string, string> = { new: 'We received your request', open: 'We are looking into it', in_progress: 'We are working on it', pending_customer: 'We need something from you', pending_third_party: 'We are waiting for a supplier', resolved: 'Solved', closed: 'Closed' }

export function PortalHome() {
  useTitle('My tickets')
  const { me } = useSession(), f = useFilters(), show = (f.get('show') || 'open') as 'open' | 'done' | 'all', status = show === 'open' ? ['new', 'open', 'in_progress', 'pending_customer', 'pending_third_party'] : show === 'done' ? ['resolved', 'closed'] : []
  const q = useGet<Page<T>>(`/tickets${qs({ status, sort: '-updated_at', page: f.page, page_size: 15 })}`, { refetchInterval: 60_000 })
  return <><PageHead title={`Hello ${me!.user.full_name.split(' ')[0]}`}><Button variant="primary" asChild><Link to="/portal/new">New ticket</Link></Button></PageHead><Tabs label="Ticket views" value={show} onChange={(v) => f.set({ show: v })} tabs={[['open', 'Open'], ['done', 'Solved'], ['all', 'All']]}><Card flush><Query q={q} empty={(d) => !d.items.length && <Empty icon={CheckCircle2} title={show === 'open' ? 'You have no open tickets' : 'Nothing here yet'} text="Something not working? Search the help articles or open a ticket." />}>{(d) => <><ul className="divide-y">{d.items.map((t) => <li key={t.id}><Link to={`/portal/tickets/${t.id}`} className="flex flex-wrap items-center justify-between gap-3 p-4 transition-colors hover:bg-muted"><span className="min-w-0"><span className="block font-semibold">{t.subject}</span><span className="text-sm text-muted-foreground">{t.ref}, updated {ago(t.updated_at)}</span></span><span className={cn('font-semibold', t.status === 'pending_customer' && 'text-warn-ink')}>{SAID[t.status]}</span></Link></li>)}</ul><Pager page={d.page} total={d.total} size={d.page_size} onPage={(page) => f.set({ page })} /></>}</Query></Card></Tabs></>
}
const schema = z.object({ subject: z.string().trim().min(3, 'Write at least 3 characters').max(300), description: z.string().trim().min(10, 'Add a little more detail').max(20000), ticket_type: z.string(), category_id: z.string(), priority: z.string() })
export function PortalNew() {
  useTitle('New ticket')
  const o = useGet<{ categories: Ref[] }>('/options'), go = useNavigate(), [files, setFiles] = useState<File[]>([]), [bad, setBad] = useState<string | null>(null), f = useZodForm(schema, { subject: '', description: '', ticket_type: 'incident', category_id: '', priority: 'medium' }), e = f.formState.errors
  const term = useDebounced(f.watch('subject').trim(), 500), hits = useGet<Page<Article>>(term.length > 5 ? `/knowledge/articles?page_size=3&q=${encodeURIComponent(term.split(/\s+/).filter((w) => w.length > 2).join(' or '))}` : null)
  const save = useAction(async (v: z.output<typeof schema>) => { const t = await api.post<T>('/tickets', { ...v, category_id: v.category_id || null }); let miss = ''; for (const x of files) { const b = new FormData(); b.append('file', x); try { await api.post(`/tickets/${t.id}/attachments`, b) } catch (y) { miss = `${x.name}: ${y instanceof ApiError ? y.message : 'not uploaded'}` } } return { t, miss } }, { quiet: true, done: (r) => (r.miss ? `Ticket sent, but a file was not added. ${r.miss}` : `${r.t.ref} was sent`), then: (r) => go(`/portal/tickets/${r.t.id}`) })
  return <><PageHead title="New ticket" /><div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_300px]"><Card><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => { setBad(null); save.mutate(v, { onError: (x) => setBad(applyErrors(x, f.setError, Object.keys(v))) }) })}><Field label="What is the problem?" error={e.subject?.message}>{(a) => <Input autoFocus placeholder="For example: I cannot open my email" {...f.register('subject')} {...a} />}</Field><Field label="Tell us more" error={e.description?.message} hint="What did you expect, what happened instead, and since when?">{(a) => <Textarea rows={7} {...f.register('description')} {...a} />}</Field>
    <div className="grid gap-4 sm:grid-cols-2"><Field label="This is">{(a) => <Select {...f.register('ticket_type')} {...a}><option value="incident">Something that does not work</option><option value="service_request">Something I need</option></Select>}</Field><Field label="How much does it affect you?">{(a) => <Select {...f.register('priority')} {...a}><option value="low">A little</option><option value="medium">I can work, but slowly</option><option value="high">I cannot work</option></Select>}</Field><Field label="Topic">{(a) => <Select {...f.register('category_id')} {...a}><option value="">I am not sure</option>{o.data?.categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>}</Field><Field label="Files" hint="Images, PDF, Office or text files">{(a) => <Input type="file" multiple className="py-2" onChange={(x) => setFiles(Array.from(x.target.files ?? []))} {...a} />}</Field></div>
    {bad && <p role="alert" className="font-medium text-bad-ink">{bad}</p>}<div><Button type="submit" variant="primary" busy={save.isPending}>Send ticket</Button></div></form></Card>
    {!!hits.data?.items.length && <Card title="These may help"><ul className="grid gap-3">{hits.data.items.map((a) => <li key={a.id}><Link to={`/portal/articles/${a.id}`} target="_blank" className="flex gap-2 font-semibold text-accent hover:underline"><BookOpen className="mt-1 size-4 shrink-0" aria-hidden />{a.title}<span className="sr-only"> (opens in a new tab)</span></Link></li>)}</ul></Card>}</div></>
}
export function PortalTicket() {
  const { id } = useParams(), qc = useQueryClient(), { me } = useSession(), [text, setText] = useState(''), q = useGet<T>(`/tickets/${id}`), ev = useGet<{ items: { id: string; type: string; status: string | null; created_at: string }[] }>(`/tickets/${id}/events`)
  useTitle(q.data?.ref ?? 'Ticket')
  useSocket(`/ws/tickets/${id}`, () => void qc.invalidateQueries({ predicate: (x) => String(x.queryKey[0]).includes(id!) }))
  const reopen = useAction(() => api.post(`/tickets/${id}/reopen`), { done: 'Your ticket is open again' })
  return <Query q={q} rows={6}>{(t) => <><PageHead title={t.subject} sub={`${t.ref}${t.category ? `, ${t.category}` : ''}`}>{t.status === 'resolved' && <Button busy={reopen.isPending} onClick={() => reopen.mutate()}>It is not solved</Button>}</PageHead>
    <div className={cn('mb-4 flex flex-wrap items-center gap-3 rounded-lg border p-4', t.status === 'pending_customer' ? 'bg-warn-soft text-warn-ink' : 'bg-card')}><strong className="text-base">{SAID[t.status]}</strong></div>{t.csat && t.csat.rating === null && <Rate id={t.id} />}{t.csat?.rating && <p className="mb-4 text-muted-foreground">You rated our support {t.csat.rating} of 5. Thank you.</p>}
    <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_240px]"><div className="grid gap-4"><Conversation ticket={t.id} description={t.description} author={me!.user.full_name} at={t.created_at} />{t.can_reply ? <ReplyBox portal ticket={t.id} text={text} setText={setText} /> : <Card><p>This ticket is closed. <Link to="/portal/new" className="font-semibold text-accent hover:underline">Open a new one</Link> if you need more help.</p></Card>}</div>
      <Card title="Progress"><ol className="grid gap-3">{ev.data?.items.map((e) => <li key={e.id}><span className="block font-semibold">{e.type === 'reopened' ? 'Opened again' : SAID[e.status ?? 'new'] ?? human(e.type)}</span><time className="text-sm text-muted-foreground" dateTime={e.created_at}>{dateTime(e.created_at)}</time></li>)}</ol></Card></div></>}</Query>
}
function Rate({ id }: { id: string }) {
  const [n, setN] = useState(0), [text, setText] = useState(''), go = useAction(() => api.post(`/tickets/${id}/csat`, { rating: n, feedback: text || null }), { done: 'Thank you for your feedback' }), words = ['', 'Very poor', 'Poor', 'Okay', 'Good', 'Very good']
  return <Card title="How did we do?" className="mb-4"><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><fieldset><legend className="sr-only">Rating</legend><div className="flex flex-wrap items-center gap-1">{[1, 2, 3, 4, 5].map((i) => <label key={i} className="grid size-11 place-items-center rounded-md has-focus-visible:outline-3 has-focus-visible:outline-ring"><input type="radio" name="rating" required className="sr-only" checked={n === i} onChange={() => setN(i)} /><Star aria-hidden className={cn('size-7', i <= n ? 'fill-accent text-accent' : 'text-input')} /><span className="sr-only">{i} of 5, {words[i]}</span></label>)}<span className="ml-2 font-semibold">{words[n]}</span></div></fieldset>{n > 0 && <><Field label="Anything you want to add?">{(a) => <Textarea rows={3} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} {...a} />}</Field><div><Button type="submit" variant="primary" busy={go.isPending}>Send feedback</Button></div></>}</form></Card>
}
export function PortalArticles() {
  useTitle('Help articles')
  const [text, setText] = useState(''), term = useDebounced(text.trim()), [page, setPage] = useState(1), q = useGet<Page<Article>>(`/knowledge/articles${qs({ q: term, page, page_size: 12 })}`)
  return <><PageHead title="Help articles" /><div className="relative mb-4"><Search className="pointer-events-none absolute top-1/2 left-3 size-[18px] -translate-y-1/2 text-muted-foreground" aria-hidden /><Input type="search" className="pl-10" aria-label="Search help articles" placeholder="Search help articles" value={text} onChange={(e) => { setText(e.target.value); setPage(1) }} /></div><Card flush><Query q={q} empty={(d) => !d.items.length && <Empty title="No article matches" text="Try other words, or open a ticket and we will help."><Button asChild variant="primary"><Link to="/portal/new">New ticket</Link></Button></Empty>}>{(d) => <><ul className="divide-y">{d.items.map((a) => <li key={a.id}><Link to={`/portal/articles/${a.id}`} className="block p-4 hover:bg-muted"><span className="font-semibold">{a.title}</span><span className="block text-muted-foreground">{a.summary}</span></Link></li>)}</ul><Pager page={d.page} total={d.total} size={d.page_size} onPage={setPage} /></>}</Query></Card></>
}
export function PortalArticle() {
  const { id } = useParams(), q = useGet<Article & { content: string }>(`/knowledge/articles/${id}`)
  useTitle(q.data?.title ?? 'Article')
  return <Query q={q}>{(a) => <><PageHead title={a.title} /><Card><Prose text={a.content} /></Card><p className="mt-4">Still stuck? <Link to="/portal/new" className="font-semibold text-accent hover:underline">Open a ticket</Link>.</p></>}</Query>
}
