import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { AiPanel } from '@/components/tickets/AiPanel'
import { SlaBadge } from '@/components/tickets/bits'
import { ReplyBox } from '@/components/tickets/Conversation'
import { NewTicket } from '@/components/tickets/NewTicket'
import { api } from '@/lib/api'
import { person, server, show } from './helpers'
import type { Sla } from '@/lib/types'

const Box = () => { const [t, set] = useState(''); return <ReplyBox ticket="t1" text={t} setText={set} /> }
describe('Replies', () => {
  it('sends a public reply by default and an internal note only when chosen', async () => {
    const calls = server({ 'GET /auth/me': person('agent', []), 'POST /tickets/t1/comments': { id: 'c1' } })
    show(<Box />)
    expect(screen.getByRole('button', { name: 'Send reply' })).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reply'), 'Hello'); await userEvent.click(screen.getByRole('button', { name: 'Send reply' }))
    await waitFor(() => expect(screen.getByLabelText('Reply')).toHaveValue(''))
    await userEvent.click(screen.getByRole('tab', { name: 'Internal note' })); await userEvent.type(screen.getByLabelText('Internal note', { selector: 'textarea' }), 'Secret'); await userEvent.click(screen.getByRole('button', { name: 'Add internal note' }))
    await waitFor(() => expect(calls.filter((c) => c.key.startsWith('POST /tickets')).map((c) => c.body)).toEqual([{ content: 'Hello', visibility: 'public' }, { content: 'Secret', visibility: 'internal' }]))
  })
  it('keeps the text when sending fails', async () => {
    server({ 'GET /auth/me': person('agent', []), 'POST /tickets/t1/comments': () => ({ status: 500, body: { error: { code: 'x', message: 'Broken' } } }) })
    show(<Box />)
    await userEvent.type(screen.getByLabelText('Reply'), 'Do not lose me'); await userEvent.click(screen.getByRole('button', { name: 'Send reply' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send reply' })).toBeEnabled())
    expect(screen.getByLabelText('Reply')).toHaveValue('Do not lose me')
  })
})
describe('New ticket', () => {
  it('validates, then shows the server’s message next to the field', async () => {
    const calls = server({ 'GET /auth/me': person('agent', []), 'GET /options': { agents: [], teams: [], categories: [], customers: [], contacts: [], tags: [], hours: [] }, 'POST /tickets': () => ({ status: 422, body: { error: { code: 'invalid', message: 'Check the fields', fields: { subject: 'This subject is not allowed' } } } }) })
    show(<NewTicket onClose={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: 'Create ticket' }))
    expect(await screen.findByText('Write at least 3 characters')).toBeInTheDocument()
    expect(calls.some((c) => c.key === 'POST /tickets')).toBe(false)
    await userEvent.type(screen.getByLabelText('Subject'), 'Printer'); await userEvent.type(screen.getByLabelText('Description'), 'Jams'); await userEvent.click(screen.getByRole('button', { name: 'Create ticket' }))
    expect(await screen.findByText('This subject is not allowed')).toBeInTheDocument()
    expect(screen.getByLabelText('Subject')).toHaveAttribute('aria-invalid', 'true')
  })
})
describe('SLA label', () => {
  const sla = (state: string, seconds: number) => ({ metric: 'resolution', state, remaining_seconds: seconds, due_at: '2026-01-01T00:00:00Z', completed_at: null }) as unknown as Sla
  it('says in words whether time is left or the deadline was missed', () => {
    server({ 'GET /auth/me': person('agent', []) })
    show(<><SlaBadge sla={sla('on_track', 7200)} /><SlaBadge sla={sla('breached', -7200)} /></>)
    expect(screen.getByText(/2 h left/)).toBeInTheDocument(); expect(screen.getByText(/2 h late/)).toBeInTheDocument()
  })
})
describe('AI suggestions', () => {
  const answer = { classification: { id: 'a1', is_model: false, provider: 'local', model: 'local-rules', created_at: new Date().toISOString(), predictions: [{ field: 'priority', value: 'high', confidence: 0.8, explanation: 'Says that nobody can work', reviewable: true, decision: null }] }, resolution: null }
  it('names the maker honestly and saves nothing until a person accepts', async () => {
    const calls = server({ 'GET /auth/me': person('agent', []), 'GET /ai/tickets/t1': answer, 'POST /ai/feedback': {} })
    show(<AiPanel ticket="t1" canUpdate onDraft={() => {}} />)
    expect(await screen.findByText(/Made by keyword rules/)).toBeInTheDocument()
    expect(calls.some((c) => c.key.startsWith('POST'))).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Accept priority: high' }))
    await waitFor(() => expect(calls.find((c) => c.key === 'POST /ai/feedback')?.body).toEqual({ analysis_id: 'a1', decisions: { priority: 'accepted' } }))
  })
  it('hides accept and reject from people who cannot change the ticket', async () => {
    server({ 'GET /auth/me': person('agent', []), 'GET /ai/tickets/t1': answer })
    show(<AiPanel ticket="t1" canUpdate={false} onDraft={() => {}} />)
    await screen.findByText(/80% sure/)
    expect(screen.queryByRole('button', { name: /Accept/ })).not.toBeInTheDocument()
  })
})
describe('Requests', () => {
  it('refreshes an expired session once and repeats the request with a CSRF header', async () => {
    document.cookie = 'siq_csrf=abc'
    let fresh = false
    const calls = server({ 'POST /thing': () => (fresh ? { status: 200, body: { ok: 1 } } : { status: 401, body: {} }), 'POST /auth/refresh': () => { fresh = true; return { status: 200, body: {} } } })
    await expect(api.post('/thing')).resolves.toEqual({ ok: 1 })
    expect(calls.map((c) => c.key)).toEqual(['POST /thing', 'POST /auth/refresh', 'POST /thing']); expect(calls[0].headers['X-CSRF-Token']).toBe('abc')
  })
})
