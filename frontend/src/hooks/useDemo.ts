import { useNavigate } from 'react-router-dom'
import { useSession } from '@/context/session'
import { api } from '@/lib/api'
import { useAction, useGet } from '.'

export type DemoRole = 'customer' | 'agent' | 'admin'
/** Role sign-in for sample data. The server decides whether it exists. */
export function useDemo() {
  const { me, reload } = useSession(), go = useNavigate()
  const q = useGet<{ enabled: boolean }>('/auth/demo')
  const enter = useAction(async (role: DemoRole) => { if (me) await api.post('/auth/logout'); await api.post('/auth/demo', { role }); await reload() }, { then: (_, role) => go(role === 'customer' ? '/portal' : '/dashboard') })
  return { on: !!q.data?.enabled, checking: q.isPending, enter }
}
