import { useState } from 'react'
import { toast } from 'sonner'
import { z } from 'zod'
import { Button, Check, Dialog, Field, Input, Select } from '@/components/ui'
import { useSession } from '@/context/session'
import { applyErrors, useAction, useOptions, useZodForm } from '@/hooks'
import { api } from '@/lib/api'

const schema = z.object({ full_name: z.string().trim().min(2, 'Enter a name'), email: z.email('Enter a valid email address'), role: z.string(), team_ids: z.array(z.string()) })
export const ROLE_HELP: Record<string, string> = { owner: 'Everything, including billing', admin: 'People, settings, SLA and automation', manager: 'Team tickets, assignments and reports', agent: 'Tickets in their teams', requester: 'The customer portal only' }

export function InviteDialog({ onClose, contact }: { onClose: () => void; contact?: { id: string; name: string; email: string } }) {
  const o = useOptions(), { me } = useSession(), [link, setLink] = useState(''), [bad, setBad] = useState<string | null>(null)
  const f = useZodForm(schema, { full_name: contact?.name ?? '', email: contact?.email ?? '', role: contact ? 'requester' : 'agent', team_ids: [] }), e = f.formState.errors, role = f.watch('role')
  const send = useAction((v: z.output<typeof schema>) => api.post<{ invite_link: string }>('/agents/invite', { ...v, contact_id: contact?.id ?? null }), { quiet: true, then: (r) => setLink(r.invite_link) })
  if (link) return <Dialog open onClose={onClose} title="Invitation ready" description="We sent it by email if email is set up. You can also share this link yourself. It works once and expires in three days."><Input readOnly aria-label="Invitation link" value={link} onFocus={(x) => x.target.select()} /><div className="mt-4 flex justify-end gap-2"><Button onClick={() => void navigator.clipboard.writeText(link).then(() => toast.success('Link copied'), () => toast.error('Copying is blocked. Select the link instead.'))}>Copy link</Button><Button variant="primary" onClick={onClose}>Done</Button></div></Dialog>
  return <Dialog open onClose={onClose} title={contact ? `Invite ${contact.name} to the portal` : 'Invite someone'}><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => send.mutate(v, { onError: (x) => setBad(applyErrors(x, f.setError, Object.keys(v))) }))}>
    <Field label="Full name" error={e.full_name?.message}>{(a) => <Input {...f.register('full_name')} {...a} />}</Field><Field label="Email" error={e.email?.message}>{(a) => <Input type="email" readOnly={!!contact} {...f.register('email')} {...a} />}</Field>
    {!contact && <><Field label="Role" hint={ROLE_HELP[role]}>{(a) => <Select {...f.register('role')} {...a}><option value="agent">Support agent</option><option value="manager">Support manager</option><option value="admin">Administrator</option>{me?.membership?.role === 'owner' && <option value="owner">Owner</option>}<option value="requester">Customer</option></Select>}</Field>
      {role !== 'requester' && <fieldset><legend className="text-sm font-semibold">Teams</legend><div className="grid sm:grid-cols-2">{o.data?.teams.map((t) => <Check key={t.id} label={t.name} value={t.id} {...f.register('team_ids')} />)}</div></fieldset>}</>}
    {bad && <p role="alert" className="font-medium text-bad-ink">{bad}</p>}<div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={send.isPending}>Create invitation</Button></div></form></Dialog>
}
