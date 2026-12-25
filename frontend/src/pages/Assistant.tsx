import { Bot, SendHorizontal, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { MadeBy, Sources } from '@/components/tickets/AiPanel'
import { Badge, Button, Card, PageHead, Textarea } from '@/components/ui'
import { useAction, useGet, useTitle } from '@/hooks'
import { api, ApiError } from '@/lib/api'
import { cn } from '@/lib/cn'
import { human } from '@/lib/format'
import type { Source } from '@/lib/types'
import { Prose } from './Knowledge'

type Answer = { text: string; tools: { name: string; ok: boolean }[]; sources: Source[]; pending: { tool: string; summary: string; token: string }[]; is_model: boolean; provider: string; model: string }
type Turn = { role: 'user' | 'assistant'; text: string; answer?: Answer }
const TRY = ['Show unassigned tickets', 'What is the team workload?', 'How do I fix a VPN that drops?', 'Find tickets about payroll']

export default function Assistant() {
  useTitle('AI assistant')
  const [log, setLog] = useState<Turn[]>([]), [text, setText] = useState(''), end = useRef<HTMLDivElement>(null), s = useGet<{ is_model: boolean; provider: string; model: string }>('/ai/status')
  const ask = useAction((turns: Turn[]) => api.post<Answer>('/ai/chat', { messages: turns.slice(-20).map(({ role, text }) => ({ role, text })) }), { quiet: true, then: (a, t) => setLog([...t, { role: 'assistant', text: a.text, answer: a }]) })
  const send = (q: string) => { if (!q.trim() || ask.isPending) return; const t: Turn[] = [...log, { role: 'user', text: q.trim() }]; setLog(t); setText(''); ask.mutate(t) }
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [log, ask.isPending])
  return <div className="mx-auto max-w-4xl"><PageHead title="AI assistant" sub="Answers from your tickets and articles, limited to what you can see">{log.length > 0 && <Button onClick={() => { setLog([]); ask.reset() }}>New conversation</Button>}</PageHead>
    {s.data && !s.data.is_model && <p className="mb-4 rounded-md bg-warn-soft px-4 py-3 text-warn-ink">No AI model is connected, so simple keyword rules look things up for you. An administrator can add an API key to get full answers.</p>}
    {!log.length && <Card><div className="grid justify-items-center gap-4 py-8 text-center"><Bot className="size-9 text-accent" aria-hidden /><p className="text-lg font-bold">What would you like to know?</p><div className="flex flex-wrap justify-center gap-2">{TRY.map((t) => <Button key={t} onClick={() => send(t)}>{t}</Button>)}</div><p className="flex items-center gap-2 text-sm text-muted-foreground"><ShieldCheck className="size-4 shrink-0" aria-hidden />It asks for your approval before it changes anything.</p></div></Card>}
    <ol className="grid gap-4" aria-label="Conversation" aria-live="polite">{log.map((m, i) => <li key={i} className={cn('max-w-[92%] rounded-lg border p-4', m.role === 'user' ? 'justify-self-end border-transparent bg-primary text-on-primary' : 'justify-self-start bg-card')}><span className="sr-only">{m.role === 'user' ? 'You' : 'Assistant'}: </span>{m.role === 'user' ? <p className="whitespace-pre-wrap">{m.text}</p> : <div className="grid gap-3"><Prose text={m.text} />{m.answer!.pending.map((p) => <Approve key={p.token} p={p} />)}<Sources items={m.answer!.sources} />{m.answer!.tools.length > 0 && <p className="text-sm text-muted-foreground">Looked at: {[...new Set(m.answer!.tools.map((t) => human(t.name.replace(/^(get|search|suggest)_/, '')).toLowerCase()))].join(', ')}</p>}<MadeBy a={m.answer!} /></div>}</li>)}{ask.isPending && <li role="status" className="text-muted-foreground">Looking that up</li>}</ol>
    {ask.error && <div role="alert" className="mt-4 flex flex-wrap items-center gap-3 rounded-md bg-bad-soft p-4 text-bad-ink">{ask.error instanceof ApiError ? ask.error.message : 'The assistant did not answer.'}<Button className="text-foreground" onClick={() => ask.mutate(log)}>Try again</Button></div>}
    <form className="sticky bottom-0 mt-4 flex items-end gap-2 bg-background py-3" onSubmit={(e) => { e.preventDefault(); send(text) }}><Textarea rows={2} aria-label="Your question" placeholder="Ask about tickets, SLA deadlines, workload or articles" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(text) } }} /><Button type="submit" variant="primary" size="icon" aria-label="Send" disabled={!text.trim() || ask.isPending}><SendHorizontal /></Button></form><div ref={end} /></div>
}
function Approve({ p }: { p: Answer['pending'][number] }) {
  const [no, setNo] = useState(false), go = useAction(() => api.post<{ done: string }>('/ai/approve', { token: p.token }), { done: (r) => r.done })
  return <div className="rounded-md border border-accent bg-accent-soft p-3 text-accent-ink"><p className="font-semibold">Waiting for your approval</p><p className="mb-3">{p.summary}</p>{go.isSuccess ? <Badge tone="ok">{go.data.done}</Badge> : no ? <Badge>Declined, nothing was changed</Badge> : <div className="flex gap-2"><Button variant="primary" busy={go.isPending} onClick={() => go.mutate()}>Approve</Button><Button className="text-foreground" onClick={() => setNo(true)}>Decline</Button></div>}</div>
}
