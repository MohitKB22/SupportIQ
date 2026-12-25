/** One way to talk to the backend: cookies for the session, a CSRF header for changes, one retry after a refresh. */
export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public fields: Record<string, string> = {}) { super(message) }
}

const BASE = '/api/v1'
const cookie = (name: string) => document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))?.split('=')[1] ?? ''
let refreshing: Promise<boolean> | null = null
let onSignedOut = () => {}
export const setSignedOutHandler = (fn: () => void) => { onSignedOut = fn }

function send(method: string, path: string, body?: unknown): Promise<Response> {
  const form = body instanceof FormData
  return fetch(BASE + path, {
    method, credentials: 'same-origin',
    headers: { ...(method === 'GET' ? {} : { 'X-CSRF-Token': cookie('siq_csrf') }), ...(body !== undefined && !form ? { 'Content-Type': 'application/json' } : {}) },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  })
}

const refresh = () => (refreshing ??= send('POST', '/auth/refresh').then((r) => r.ok, () => false).finally(() => { refreshing = null }))

async function raw(method: string, path: string, body?: unknown): Promise<Response> {
  let r: Response
  try {
    r = await send(method, path, body)
    if (r.status === 401 && !/^\/auth\/(login|register|refresh|accept-invite|reset-password)/.test(path)) {
      if (cookie('siq_csrf') && (await refresh())) r = await send(method, path, body)
      if (r.status === 401) onSignedOut()
    }
  } catch {
    throw new ApiError(0, 'offline', 'Cannot reach SupportIQ. Check your connection and try again.')
  }
  if (!r.ok) {
    const e = (await r.json().catch(() => null))?.error
    throw new ApiError(r.status, e?.code ?? 'error', e?.message ?? 'Something went wrong. Try again.', e?.fields)
  }
  return r
}

export async function request<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await raw(method, path, body)
  return (r.status === 204 ? undefined : await r.json()) as T
}
export const api = {
  get: <T,>(p: string) => request<T>('GET', p),
  post: <T = unknown,>(p: string, b: unknown = {}) => request<T>('POST', p, b),
  patch: <T = unknown,>(p: string, b: unknown = {}) => request<T>('PATCH', p, b),
  put: <T = unknown,>(p: string, b: unknown = {}) => request<T>('PUT', p, b),
  del: (p: string) => request<void>('DELETE', p),
}

export async function download(path: string, name: string) {
  const url = URL.createObjectURL(await (await raw('GET', path)).blob())
  Object.assign(document.createElement('a'), { href: url, download: name }).click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

/** Builds a query string and leaves out empty values. */
export function qs(params: Record<string, unknown>) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) for (const x of Array.isArray(v) ? v : [v]) if (x !== undefined && x !== null && x !== '' && x !== false) p.append(k, String(x))
  const s = p.toString()
  return s ? `?${s}` : ''
}
