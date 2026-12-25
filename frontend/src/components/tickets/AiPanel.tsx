import { BookOpen, Check, ClipboardCopy, History, HelpCircle, Sparkles, ThumbsDown, ThumbsUp, TicketIcon, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { Badge, Button, Card, Input, Loading } from '@/components/ui'
import { useAction, useGet } from '@/hooks'
import { api } from '@/lib/api'
import { ago, human } from '@/lib/format'
import type { Classification, Resolution, Source } from '@/lib/types'

/** Says plainly whether a model or keyword rules made this. */
export const MadeBy = ({ a }: { a: { is_model: boolean; provider: string; model: string; created_at?: string } }) => <p className="text-sm text-muted-foreground">{a.is_model ? `Made by ${a.model}` : 'Made by keyword rules. No AI model is connected.'}{a.created_at && `, ${ago(a.created_at)}`}</p>
export const Sources = ({ items }: { items: Source[] }) => { const seen = new Map(items.map((s) => [s.article_id ?? s.ticket_id, s])); return seen.size ? <div><p className="text-sm font-semibold">Sources</p><ul className="mt-1 grid gap-0.5">{[...seen.values()].map((s) => <li key={s.article_id ?? s.ticket_id}><Link className="flex items-start gap-2 py-1.5 font-semibold text-accent hover:underline [&_svg]:mt-1 [&_svg]:size-4 [&_svg]:shrink-0" to={s.kind === 'article' ? `/knowledge/${s.article_id}` : `/tickets/${s.ticket_id}`}>{s.kind === 'article' ? <BookOpen aria-hidden /> : <TicketIcon aria-hidden />}{s.title}</Link></li>)}</ul></div> : null }
const BASIS = { verified: ['ok', Check, 'From the ticket'], knowledge_base: ['accent', BookOpen, 'From an article'], historical: ['neutral', History, 'From a past ticket'], hypothesis: ['warn', HelpCircle, 'Unproven idea'] } as const

export function AiPanel({ ticket, canUpdate, onDraft }: { ticket: string; canUpdate: boolean; onDraft: (t: string) => void }) {
  const q = useGet<{ classification: Classification | null; resolution: Resolution | null }>(`/ai/tickets/${ticket}`)
  const [ask, setAsk] = useState('')
  const suggest = useAction(() => api.post('/ai/suggest-resolution', { ticket_id: ticket, question: ask }), { then: () => setAsk('') })
  const again = useAction(() => api.post('/ai/classify-ticket', { ticket_id: ticket }))
  const review = useAction((b: { analysis_id: string; decisions?: Record<string, string>; feedback?: string }) => api.post('/ai/feedback', b), { done: 'Saved' })
  if (q.isPending) return <Card title="AI suggestions"><Loading rows={3} /></Card>
  if (!q.data) return null
  const c = q.data.classification, r = q.data.resolution, wait = c?.predictions.filter((p) => p.reviewable && !p.decision) ?? []
  return <>
    <Card title={<span className="flex items-center gap-2"><Sparkles className="size-[18px] text-accent" aria-hidden />AI classification</span>} action={<Button variant="ghost" size="sm" busy={again.isPending} onClick={() => again.mutate()}>Run again</Button>}>
      {!c ? <p className="text-muted-foreground">Not classified yet. This usually takes a few seconds after a ticket is created.</p> : <div className="grid gap-3"><ul className="grid gap-3">{c.predictions.map((p) => <li key={p.field} className="flex items-start justify-between gap-2"><div className="min-w-0"><p><span className="text-muted-foreground">{human(p.field)}:</span> <strong className="[overflow-wrap:anywhere]">{p.field === 'tags' ? p.value : human(p.value)}</strong>{p.confidence !== null && <span className="text-sm text-muted-foreground"> {Math.round(p.confidence * 100)}% sure</span>}</p><p className="text-sm text-muted-foreground">{p.explanation}</p></div>
        {p.decision ? <Badge tone={p.decision === 'rejected' ? 'neutral' : 'ok'}>{human(p.decision)}</Badge> : p.reviewable && canUpdate && <span className="flex shrink-0"><Button variant="ghost" size="icon" aria-label={`Accept ${p.field}: ${p.value}`} disabled={review.isPending} onClick={() => review.mutate({ analysis_id: c.id, decisions: { [p.field]: 'accepted' } })}><Check /></Button><Button variant="ghost" size="icon" aria-label={`Reject ${p.field}: ${p.value}`} disabled={review.isPending} onClick={() => review.mutate({ analysis_id: c.id, decisions: { [p.field]: 'rejected' } })}><X /></Button></span>}</li>)}</ul>
        {canUpdate && wait.length > 1 && <Button busy={review.isPending} onClick={() => review.mutate({ analysis_id: c.id, decisions: Object.fromEntries(wait.map((p) => [p.field, 'accepted'])) })}>Accept all {wait.length}</Button>}<MadeBy a={c} /></div>}</Card>
    <Card title="Resolution help"><form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); suggest.mutate() }}><Input aria-label="Ask about this ticket" placeholder="How do I resolve this?" value={ask} onChange={(e) => setAsk(e.target.value)} /><Button type="submit" variant="primary" busy={suggest.isPending}>Ask</Button></form>
      {r && <div className="mt-4 grid gap-4">{r.sla_risk.map((s) => <p key={s.text} className="rounded-md bg-warn-soft px-3 py-2 font-semibold text-warn-ink">{s.text}</p>)}
        {(['cause', 'step'] as const).map((k) => { const xs = r.actions.filter((x) => x.section === k); return xs.length > 0 && <div key={k}><p className="font-bold">{k === 'cause' ? 'Possible causes' : 'What to try'}</p><ol className="mt-2 grid gap-2.5">{xs.map((x, i) => { const [tone, I, label] = BASIS[x.basis as keyof typeof BASIS] ?? BASIS.hypothesis; return <li key={i}>{x.text}<span className="mt-1 block"><Badge tone={tone} icon={I}>{label}</Badge></span></li> })}</ol></div> })}
        {!r.actions.length && <p>No article or past ticket covers this problem yet.</p>}
        {r.missing_information.length > 0 && <div><p className="font-bold">Still missing</p><ul className="mt-1 list-disc pl-5">{r.missing_information.map((m) => <li key={m}>{m}</li>)}</ul></div>}
        <details className="rounded-md border"><summary className="min-h-11 px-3 py-2.5 font-bold">Draft reply</summary><p className="border-t p-3 whitespace-pre-wrap">{r.draft_reply}</p></details>
        <div className="flex flex-wrap gap-2">{canUpdate && <Button variant="primary" onClick={() => onDraft(r.draft_reply)}>Edit as reply</Button>}<Button onClick={() => void navigator.clipboard.writeText(r.draft_reply).then(() => toast.success('Draft copied'), () => toast.error('Copying is blocked by the browser.'))}><ClipboardCopy aria-hidden />Copy</Button></div>
        <Sources items={r.sources} /><div className="flex items-center justify-between gap-2"><MadeBy a={r} />{r.feedback ? <Badge>{human(r.feedback)}</Badge> : <span className="flex shrink-0"><Button variant="ghost" size="icon" aria-label="Helpful" onClick={() => review.mutate({ analysis_id: r.id, feedback: 'helpful' })}><ThumbsUp /></Button><Button variant="ghost" size="icon" aria-label="Not helpful" onClick={() => review.mutate({ analysis_id: r.id, feedback: 'not_helpful' })}><ThumbsDown /></Button></span>}</div></div>}</Card></>
}
