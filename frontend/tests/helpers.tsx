import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { SessionProvider } from '@/context/session'
import { ThemeProvider } from '@/context/theme'

type Reply = unknown | ((body: unknown) => { status: number; body: unknown })
/** A pretend server: "GET /auth/me" maps to an answer. Calls are kept so a test can read what was sent. */
export function server(routes: Record<string, Reply>) {
  const calls: { key: string; body: unknown; headers: Record<string, string> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const key = `${init.method ?? 'GET'} ${url.replace('/api/v1', '').split('?')[0]}`, body = typeof init.body === 'string' ? JSON.parse(init.body) : init.body
    calls.push({ key, body, headers: init.headers as Record<string, string> })
    const r = routes[key]
    const out = r === undefined ? { status: 404, body: { error: { code: 'not_found', message: `No route ${key}` } } } : typeof r === 'function' ? (r as (b: unknown) => { status: number; body: unknown })(body) : { status: 200, body: r }
    return new Response(JSON.stringify(out.body), { status: out.status, headers: { 'Content-Type': 'application/json' } })
  }))
  return calls
}
export const person = (role: string, permissions: string[]) => ({ user: { id: 'u1', full_name: 'Test Person', email: 't@example.com', is_platform_admin: false }, membership: { id: 'm1', role }, organization: { id: 'o1', name: 'Acme', timezone: 'UTC' }, organizations: [{ id: 'o1', name: 'Acme', role }], permissions })
export const show = (ui: ReactNode, at = '/') => render(<ThemeProvider><QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MemoryRouter initialEntries={[at]}><SessionProvider>{ui}</SessionProvider></MemoryRouter></QueryClientProvider></ThemeProvider>)
