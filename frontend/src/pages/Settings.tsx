import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PLATFORM, SETTINGS } from '@/components/layout/nav'
import { Card, PageHead } from '@/components/ui'
import { useSession } from '@/context/session'
import { useTitle } from '@/hooks'

export default function SettingsHub() {
  useTitle('Settings')
  const { can, me } = useSession()
  const groups = [...SETTINGS, ...(me?.user.is_platform_admin ? [{ title: 'Installation', items: [PLATFORM] }] : [])].map((g) => ({ ...g, items: g.items.filter((i) => (!i.need || can(i.need)) && (me?.organization || i.to === '/profile' || i.to === '/platform')) })).filter((g) => g.items.length)
  return <><PageHead title="Settings" /><div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2 xl:grid-cols-3">{groups.map((g) => <Card key={g.title} title={<h2>{g.title}</h2>} flush><ul className="divide-y">{g.items.map(({ to, label, text, icon: I }) => <li key={to}><Link to={to} className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-muted"><I className="size-5 shrink-0 text-accent" aria-hidden /><span className="min-w-0 flex-1"><span className="block font-semibold">{label}</span><span className="block text-sm text-muted-foreground">{text}</span></span><ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden /></Link></li>)}</ul></Card>)}</div></>
}
