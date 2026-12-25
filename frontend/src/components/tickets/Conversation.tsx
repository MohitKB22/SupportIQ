import { Lock, Paperclip, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { Button, Card, Query, Tabs, Textarea } from '@/components/ui'
import { useAction, useGet } from '@/hooks'
import { api, ApiError, download } from '@/lib/api'
import { cn } from '@/lib/cn'
import { dateTime, initials, size } from '@/lib/format'
import type { Comment, FileRef } from '@/lib/types'

export const Files = ({ files, ticket }: { files: FileRef[]; ticket: string }) => files.length ? <ul className="mt-3 flex flex-wrap gap-2">{files.map((f) => <li key={f.id}><Button className="max-w-72" onClick={() => void download(`/tickets/${ticket}/attachments/${f.id}`, f.name)}><Paperclip aria-hidden /><span className="truncate">{f.name}</span><span className="font-normal text-muted-foreground">{size(f.size)}</span></Button></li>)}</ul> : null

export function Conversation({ ticket, description, author, at }: { ticket: string; description: string; author: string; at: string }) {
  const q = useGet<{ items: Comment[]; attachments: FileRef[] }>(`/tickets/${ticket}/comments`)
  return <Query q={q} rows={3}>{(d) => <ol className="grid gap-3" aria-label="Conversation">
    <Message name={author} at={at}><p className="whitespace-pre-wrap">{description}</p><Files files={d.attachments} ticket={ticket} /></Message>
    {d.items.map((c) => <Message key={c.id} name={c.author} at={c.created_at} staff={c.from_staff} internal={c.visibility === 'internal'}><p className="whitespace-pre-wrap">{c.content}</p><Files files={c.attachments} ticket={ticket} /></Message>)}</ol>}</Query>
}
const Message = ({ name, at, staff, internal, children }: { name: string; at: string; staff?: boolean; internal?: boolean; children: React.ReactNode }) =>
  <li className={cn('rounded-lg border p-4', internal ? 'border-dashed border-warn-ink/50 bg-warn-soft text-warn-ink' : 'bg-card')}><div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1">
    <span aria-hidden className={cn('grid size-8 place-items-center rounded-full text-xs font-bold', staff ? 'bg-primary text-on-primary' : 'bg-muted text-foreground')}>{initials(name)}</span><strong>{name}</strong>
    {internal ? <span className="flex items-center gap-1 text-sm font-semibold"><Lock className="size-3.5" aria-hidden />Internal note</span> : staff && <span className="text-sm text-muted-foreground">Support</span>}<time dateTime={at} className={cn('ml-auto text-sm', !internal && 'text-muted-foreground')}>{dateTime(at)}</time></div><div className="max-w-[75ch] [overflow-wrap:anywhere]">{children}</div></li>

/** The two modes look different on purpose, so an internal note is never sent to a customer by mistake. */
export function ReplyBox({ ticket, portal, text, setText }: { ticket: string; portal?: boolean; text: string; setText: (t: string) => void }) {
  const [mode, setMode] = useState<'public' | 'internal'>('public'), [files, setFiles] = useState<File[]>([])
  const input = useRef<HTMLInputElement>(null), note = mode === 'internal'
  const send = useAction(async () => {
    const c = await api.post<{ id: string }>(`/tickets/${ticket}/comments`, { content: text, visibility: mode })
    const failed: string[] = []
    for (const f of files) { const b = new FormData(); b.append('file', f); b.append('comment_id', c.id); try { await api.post(`/tickets/${ticket}/attachments`, b) } catch (e) { failed.push(`${f.name}: ${e instanceof ApiError ? e.message : 'not uploaded'}`) } }
    return failed
  }, { done: (f) => (f.length ? `Sent, but a file was not added. ${f[0]}` : note ? 'Note added' : 'Reply sent'), then: () => { setText(''); setFiles([]) } })
  return <Card className={note ? 'border-dashed border-warn-ink/60 bg-warn-soft' : ''}>
    {!portal && <div className="mb-3"><Tabs label="Kind of message" value={mode} onChange={setMode} tabs={[['public', 'Reply to customer'], ['internal', <span key="i" className="flex items-center gap-1.5"><Lock className="size-4" aria-hidden />Internal note</span>]]} /></div>}
    <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate() }}><Textarea rows={5} className="text-foreground" aria-label={note ? 'Internal note' : 'Reply'} placeholder={note ? 'Only your team sees this. Write @Full Name to notify someone.' : portal ? 'Write a reply' : 'The customer will see this reply'} value={text} onChange={(e) => setText(e.target.value)} />
      {files.length > 0 && <ul className="mt-2 flex flex-wrap gap-2">{files.map((f, i) => <li key={i} className="flex items-center gap-1 rounded-md border bg-card pl-3 text-sm text-foreground"><span className="max-w-52 truncate">{f.name}</span><Button variant="ghost" size="icon" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}><X /></Button></li>)}</ul>}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-foreground"><Button onClick={() => input.current?.click()}><Paperclip aria-hidden />Attach files</Button><input ref={input} type="file" multiple hidden onChange={(e) => { setFiles([...files, ...Array.from(e.target.files ?? [])]); e.target.value = '' }} />
        <Button type="submit" variant={note ? 'dark' : 'primary'} busy={send.isPending} disabled={!text.trim()}>{note ? 'Add internal note' : 'Send reply'}</Button></div></form></Card>
}
