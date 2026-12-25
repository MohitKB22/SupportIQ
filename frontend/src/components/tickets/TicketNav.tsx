import { NavLink } from 'react-router-dom'
import { TICKET_NAV } from '@/components/layout/nav'
import { useSession } from '@/context/session'
import { cn } from '@/lib/cn'

/** Tickets, queue, requests and incidents are one place with four views. */
export function TicketNav() {
  const { can } = useSession()
  return <nav aria-label="Ticket pages" className="relative mb-4 overflow-x-auto"><ul className="inline-flex gap-1 rounded-lg bg-muted p-1">{TICKET_NAV.filter((t) => !t.need || can(t.need)).map((t) => <li key={t.to}><NavLink end to={t.to} className={({ isActive }) => cn('flex min-h-10 items-center rounded-md px-3.5 font-semibold whitespace-nowrap', isActive ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground')}>{t.label}</NavLink></li>)}</ul></nav>
}
