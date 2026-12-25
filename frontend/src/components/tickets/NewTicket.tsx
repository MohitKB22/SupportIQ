import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { z } from 'zod'
import { Button, Dialog, Field, Input, Select, Textarea } from '@/components/ui'
import { applyErrors, useAction, useOptions, useZodForm } from '@/hooks'
import { api } from '@/lib/api'
import type { Ticket } from '@/lib/types'

export const ticketSchema = z.object({
  subject: z.string().trim().min(3, 'Write at least 3 characters').max(300, 'Keep it under 300 characters'), description: z.string().trim().min(1, 'Describe the problem').max(20000),
  ticket_type: z.string(), priority: z.string(), category_id: z.string(), customer_contact_id: z.string(), customer_id: z.string(), assigned_team_id: z.string(), assigned_agent_membership_id: z.string(), tags: z.string(),
})
export function NewTicket({ onClose, type = 'incident', customer = '' }: { onClose: () => void; type?: string; customer?: string }) {
  const o = useOptions(), go = useNavigate()
  const [problem, setProblem] = useState<string | null>(null)
  const f = useZodForm(ticketSchema, { subject: '', description: '', ticket_type: type, priority: 'medium', category_id: '', customer_contact_id: '', customer_id: customer, assigned_team_id: '', assigned_agent_membership_id: '', tags: '' })
  const e = f.formState.errors, cust = f.watch('customer_id')
  const save = useAction((v: z.output<typeof ticketSchema>) => api.post<Ticket>('/tickets', { ...Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x === '' ? null : x])), tags: v.tags.split(',').map((t) => t.trim()).filter(Boolean) }),
    { quiet: true, done: (t) => `${t.ref} created`, then: (t) => { onClose(); go(`/tickets/${t.id}`) } })
  const pick = (name: keyof z.input<typeof ticketSchema>, label: string, items: { id: string; name: string }[] = [], none = 'Not set') =>
    <Field label={label}>{(a) => <Select {...a} {...f.register(name)}><option value="">{none}</option>{items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>}</Field>
  return <Dialog open wide onClose={onClose} title="Create ticket"><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => { setProblem(null); save.mutate(v, { onError: (x) => setProblem(applyErrors(x, f.setError, Object.keys(v))) }) })}>
    <Field label="Subject" error={e.subject?.message}>{(a) => <Input {...a} {...f.register('subject')} autoFocus />}</Field>
    <Field label="Description" error={e.description?.message}>{(a) => <Textarea rows={5} {...a} {...f.register('description')} />}</Field>
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Type">{(a) => <Select {...a} {...f.register('ticket_type')}><option value="incident">Incident</option><option value="service_request">Service request</option><option value="problem">Problem</option><option value="change_request">Change request</option></Select>}</Field>
      <Field label="Priority">{(a) => <Select {...a} {...f.register('priority')}><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="urgent">Urgent</option></Select>}</Field>
      {pick('customer_id', 'Customer', o.data?.customers, 'Internal, no customer')}{pick('customer_contact_id', 'Contact', o.data?.contacts.filter((c) => !cust || c.customer_id === cust))}
      {pick('category_id', 'Category', o.data?.categories.filter((c) => c.is_active), 'Let AI suggest one')}{pick('assigned_team_id', 'Team', o.data?.teams, 'From the category')}
      {pick('assigned_agent_membership_id', 'Agent', o.data?.agents, 'Nobody yet')}<Field label="Tags" hint="Separate tags with commas">{(a) => <Input {...a} {...f.register('tags')} />}</Field>
    </div>
    {problem && <p role="alert" className="font-medium text-bad-ink">{problem}</p>}
    <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={save.isPending}>Create ticket</Button></div></form></Dialog>
}
