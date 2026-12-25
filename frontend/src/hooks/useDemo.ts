import { useNavigate } from 'react-router-dom'
import { useSession } from '@/context/session'
import { api } from '@/lib/api'
import { useAction, useGet } from '.'

export type DemoRole = 'customer' | 'agent' | 'admin'
/** Role sign-in for sample data. The server decides whether it exists. */
export function useDemo() {
  const { me, reload } = useSession(), go = useNavigate()
  const on = !!useGet<{ enabled: boolean }>('/auth/demo').data?.enabled
  const enter = useAction(async (role: DemoRole) => { if (me) await api.post('/auth/logout'); await api.post('/auth/demo', { role }); await reload() }, { then: () => go('/') })
  return { on, enter }
}
