import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useSession } from '@/context/session'
import { api, isAsleep, patient } from '@/lib/api'
import { useAction } from '.'

export type DemoRole = 'customer' | 'agent' | 'admin'
/** Set when the browser app is built for the public demo, so the welcome page is right before the server answers. */
export const DEMO_BUILD = import.meta.env.VITE_DEMO === 'true'

async function untilAwake() {
  for (let i = 0; ; i++) {
    try { return void (await api.get('/auth/demo')) } catch (e) { if (!isAsleep(e) || i > 80) throw e }
    await new Promise((r) => setTimeout(r, 3000))
  }
}
/** Role sign-in for sample data. The server decides whether it exists. */
export function useDemo() {
  const { me, reload } = useSession(), go = useNavigate(), [slow, setSlow] = useState(false)
  const q = useQuery({ queryKey: ['/auth/demo'], queryFn: () => api.get<{ enabled: boolean }>('/auth/demo'), ...patient })
  useEffect(() => { if (!q.isPending) return setSlow(false); const t = setTimeout(() => setSlow(true), 2500); return () => clearTimeout(t) }, [q.isPending])
  const enter = useAction(async (role: DemoRole) => { await untilAwake(); if (me) await api.post('/auth/logout'); await api.post('/auth/demo', { role }); await reload() }, { then: (_, role) => go(role === 'customer' ? '/portal' : '/dashboard') })
  return { on: q.data ? q.data.enabled : DEMO_BUILD, checking: q.isPending, waking: q.isPending && slow, enter }
}
