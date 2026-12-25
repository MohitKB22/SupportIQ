import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import App from '@/App'
import { person, server, show } from './helpers'

const out = () => ({ status: 401, body: { error: { code: 'not_signed_in', message: 'Sign in to continue.' } } })
const quiet = { 'GET /notifications': { items: [], total: 0, unread: 0, page: 1, page_size: 8 }, 'POST /auth/ws-ticket': () => ({ status: 503, body: {} }), 'GET /auth/demo': { enabled: false } }

describe('Welcome and sign-in', () => {
  it('enters a workspace by role when demo mode is on', async () => {
    let role = ''
    const calls = server({ ...quiet, 'GET /auth/demo': { enabled: true }, 'GET /auth/me': () => (role ? { status: 200, body: person('requester', []) } : out()), 'POST /auth/demo': (b: unknown) => { role = (b as { role: string }).role; return { status: 200, body: { ok: true } } }, 'GET /tickets': { items: [], total: 0, page: 1, page_size: 15 } })
    show(<App />)
    await screen.findByText(/These roles open sample data/)
    await userEvent.click(screen.getByRole('button', { name: /Customer/ }))
    await screen.findByRole('heading', { name: 'Hello Test' })
    expect(calls.find((c) => c.key === 'POST /auth/demo')?.body).toEqual({ role: 'customer' })
  })
  it('returns to the roles, not to a password form, when a demo session is lost', async () => {
    server({ ...quiet, 'GET /auth/demo': { enabled: true }, 'GET /auth/me': out })
    show(<App />, '/dashboard')
    expect(await screen.findByRole('heading', { name: 'Welcome to SupportIQ' })).toBeInTheDocument()
  })
  it('sends a signed-in person past the welcome page when demo mode is off', async () => {
    server({ ...quiet, 'GET /auth/me': person('requester', []), 'GET /tickets': { items: [], total: 0, page: 1, page_size: 15 } })
    show(<App />)
    expect(await screen.findByRole('heading', { name: 'Hello Test' })).toBeInTheDocument()
  })
  it('leads to the sign-in form when demo mode is off', async () => {
    const calls = server({ ...quiet, 'GET /auth/me': out })
    show(<App />)
    await userEvent.click(await screen.findByRole('button', { name: /Administrator/ }))
    expect(await screen.findByLabelText('Password')).toBeInTheDocument()
    expect(calls.some((c) => c.key === 'POST /auth/demo')).toBe(false)
  })
  it('checks the form before sending and shows the server’s answer', async () => {
    const calls = server({ ...quiet, 'GET /auth/me': out, 'POST /auth/login': () => ({ status: 401, body: { error: { code: 'unauthorized', message: 'The email or password is not correct.' } } }) })
    show(<App />, '/login')
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument()
    expect(calls.some((c) => c.key === 'POST /auth/login')).toBe(false)
    await userEvent.type(screen.getByLabelText('Email'), 'a@b.co'); await userEvent.type(screen.getByLabelText('Password'), 'wrong'); await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('The email or password is not correct.')).toBeInTheDocument()
  })
})

describe('Navigation', () => {
  it('keeps the sidebar to daily work plus Settings', async () => {
    server({ ...quiet, 'GET /auth/me': person('owner', ['ticket.view', 'incident.view', 'customer.view', 'kb.view', 'ai.use', 'analytics.view', 'agent.view', 'sla.view', 'automation.view', 'org.manage', 'user.manage', 'role.manage', 'integration.manage', 'audit.view', 'billing.manage']) })
    show(<App />, '/settings')
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getAllByRole('link').map((l) => l.textContent)).toEqual(['Dashboard', 'Tickets', 'Customers', 'Knowledge Base', 'AI Assistant', 'Reports', 'Settings'])
    for (const n of [/Support Agents/, /Teams/, /SLA Management/, /Automation/, /User Management/, /Roles & Permissions/, /Integrations/, /Audit Logs/, /Subscription & Billing/]) expect(await screen.findByRole('link', { name: n })).toBeInTheDocument()
  })
  it('shows an agent only the settings the role may open, and blocks the rest by address', async () => {
    server({ ...quiet, 'GET /auth/me': person('agent', ['ticket.view', 'agent.view']) })
    show(<App />, '/settings')
    expect(await screen.findByRole('link', { name: /Teams/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Audit Logs/ })).not.toBeInTheDocument()
  })
  it('explains a page the role cannot use', async () => {
    const calls = server({ ...quiet, 'GET /auth/me': person('agent', ['ticket.view']) })
    show(<App />, '/settings/audit')
    expect(await screen.findByText('Your role does not include this page')).toBeInTheDocument()
    expect(calls.some((c) => c.key === 'GET /audit-logs')).toBe(false)
  })
  it('sends a customer to the portal from any staff address', async () => {
    server({ ...quiet, 'GET /auth/me': person('requester', ['ticket.create']), 'GET /tickets': { items: [], total: 0, page: 1, page_size: 15 } })
    show(<App />, '/customers')
    expect(await screen.findByText('You have no open tickets')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument())
  })
})
