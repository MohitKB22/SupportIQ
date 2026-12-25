import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { person, server, show } from './helpers'

// Read once when the module loads, so it is set before the app is imported.
vi.hoisted(() => vi.stubEnv('VITE_DEMO', 'true'))
import App from '@/App'

it('shows the roles at once while the server sleeps, then opens the chosen workspace', async () => {
  let up = false, role = ''
  const asleep = () => ({ status: 502, body: 'Bad Gateway' }), ok = (body: unknown) => ({ status: 200, body })
  const calls = server({
    'GET /notifications': { items: [], total: 0, unread: 0, page: 1, page_size: 8 }, 'POST /auth/ws-ticket': () => ({ status: 503, body: {} }), 'GET /tickets': { items: [], total: 0, page: 1, page_size: 15 },
    'GET /auth/demo': () => (up ? ok({ enabled: true }) : asleep()), 'GET /auth/me': () => (!up ? asleep() : role ? ok(person('requester', [])) : { status: 401, body: {} }),
    'POST /auth/demo': (b: unknown) => { role = (b as { role: string }).role; return ok({ ok: true }) },
  })
  show(<App />)
  await userEvent.click(await screen.findByRole('button', { name: /^Customer.*Open workspace/ }))
  expect(await screen.findByText(/Your workspace opens by itself/, {}, { timeout: 5000 })).toBeInTheDocument()
  expect(calls.some((c) => c.key === 'POST /auth/demo')).toBe(false)
  up = true
  expect(await screen.findByRole('heading', { name: 'Hello Test' }, { timeout: 12_000 })).toBeInTheDocument()
}, 25_000)
