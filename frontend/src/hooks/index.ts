import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useForm, type DefaultValues, type FieldValues, type Path, type UseFormSetError } from 'react-hook-form'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import type { z } from 'zod'
import { api, ApiError } from '@/lib/api'
import type { Options } from '@/lib/types'

export const useGet = <T,>(path: string | null, opts: { refetchInterval?: number } = {}) =>
  useQuery({ queryKey: [path], queryFn: () => api.get<T>(path!), enabled: path !== null, ...opts })
export const useOptions = () => useQuery({ queryKey: ['/options'], queryFn: () => api.get<Options>('/options'), staleTime: 60_000 })

/** Runs a change, shows the outcome, then reloads whatever is on screen. */
export function useAction<A = void, R = unknown>(fn: (a: A) => Promise<R>, opts: { done?: string | ((r: R) => string | undefined); then?: (r: R, a: A) => void; quiet?: boolean } = {}) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (r, a) => {
      void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'me' })
      const text = typeof opts.done === 'function' ? opts.done(r) : opts.done
      if (text) toast.success(text)
      opts.then?.(r, a)
    },
    onError: (e) => { if (!opts.quiet) toast.error(e instanceof ApiError ? e.message : 'Something went wrong. Try again.') },
  })
}

export function useZodForm<S extends z.ZodType<FieldValues, FieldValues>>(schema: S, defaultValues: DefaultValues<z.input<S>>) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  return useForm<z.input<S>, unknown, z.output<S>>({ resolver: zodResolver(schema as any) as any, defaultValues })
}
/** Puts the server's field messages next to the matching fields. Returns the general message if there is no match. */
export function applyErrors<T extends FieldValues>(e: unknown, setError: UseFormSetError<T>, known: string[]): string | null {
  if (!(e instanceof ApiError)) return 'Something went wrong. Try again.'
  let hit = false
  for (const [k, m] of Object.entries(e.fields)) if (known.includes(k)) { setError(k as Path<T>, { message: m }); hit = true }
  return hit ? null : e.message
}

/** Filters live in the address, so a view can be shared and the back button works. */
export function useFilters() {
  const [p, set] = useSearchParams()
  return {
    p, get: (k: string) => p.get(k) ?? '', all: (k: string) => p.getAll(k), page: Number(p.get('page') ?? 1),
    set: (changes: Record<string, string | string[] | number | null>) => set((old) => {
      const n = new URLSearchParams(old)
      if (!('page' in changes)) n.delete('page')
      for (const [k, v] of Object.entries(changes)) { n.delete(k); for (const x of Array.isArray(v) ? v : [v]) if (x !== null && x !== '') n.append(k, String(x)) }
      return n
    }, { replace: true }),
  }
}
export function useDebounced<T>(value: T, ms = 300) {
  const [v, set] = useState(value)
  useEffect(() => { const t = setTimeout(() => set(value), ms); return () => clearTimeout(t) }, [value, ms])
  return v
}
export function useTitle(t: string) { useEffect(() => { document.title = `${t} | SupportIQ` }, [t]) }

/** Keeps a socket open while the page is. Asks for a new single-use pass each time and waits longer after each failure. */
export function useSocket(path: string | null, onMessage: (m: { type: string; title?: string; message?: string; kind?: string }) => void) {
  const cb = useRef(onMessage)
  cb.current = onMessage
  useEffect(() => {
    if (!path) return
    let ws: WebSocket | undefined, timer: ReturnType<typeof setTimeout>, tries = 0, over = false
    const retry = () => { if (!over) timer = setTimeout(open, Math.min(60_000, 1000 * 2 ** tries++)) }
    async function open() {
      try {
        const { ticket } = await api.post<{ ticket: string }>('/auth/ws-ticket')
        if (over) return
        const base = import.meta.env.VITE_WS_URL || location.origin.replace(/^http/, 'ws')
        ws = new WebSocket(`${base}${path}?ticket=${encodeURIComponent(ticket)}`)
        ws.onmessage = (e) => { tries = 0; const m = JSON.parse(e.data); if (m.type !== 'ready') cb.current(m) }
        ws.onclose = retry
      } catch { retry() }
    }
    void open()
    return () => { over = true; clearTimeout(timer); if (ws) { ws.onclose = null; ws.close() } }
  }, [path])
}
