import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from 'react'
import { api, patient, setSignedOutHandler } from '@/lib/api'
import { setZone } from '@/lib/format'
import type { Me } from '@/lib/types'

type Session = { me: Me | null; loading: boolean; can: (p: string) => boolean; reload: () => Promise<void>; signOut: () => Promise<void>; switchTo: (org: string) => Promise<void> }
const Ctx = createContext<Session>(null!)
export const useSession = () => useContext(Ctx)

/** Where a signed-in person starts. The address / belongs to the welcome page. */
export const homeOf = (me: Me) => (me.membership?.role === 'requester' ? '/portal' : me.organization ? '/dashboard' : '/platform')

export function SessionProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['me'], queryFn: () => api.get<Me>('/auth/me').catch((e) => { if (e.status === 401) return null; throw e }), staleTime: 60_000, ...patient })
  const me = q.data ?? null
  setZone(me?.organization?.timezone)
  useEffect(() => setSignedOutHandler(() => qc.setQueryData(['me'], null)), [qc])
  const reload = useCallback(async () => { qc.removeQueries({ predicate: (x) => x.queryKey[0] !== 'me' && x.queryKey[0] !== '/auth/demo' }); await qc.refetchQueries({ queryKey: ['me'] }) }, [qc])
  const value = useMemo<Session>(() => ({
    me, loading: q.isPending, reload, can: (p) => !!me?.permissions.includes(p),
    signOut: async () => { await api.post('/auth/logout').catch(() => {}); qc.clear(); qc.setQueryData(['me'], null) },
    switchTo: async (organization_id) => { await api.post('/auth/switch-organization', { organization_id }); await reload() },
  }), [me, q.isPending, reload, qc])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
