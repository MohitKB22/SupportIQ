import { ArrowLeft, Bell, BookOpen, Building2, Check, ChevronsUpDown, HelpCircle, LogOut, Menu as MenuIcon, Moon, Plus, Search, Sun, UserRound, Users, X } from 'lucide-react'
import { Dialog as D } from 'radix-ui'
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { NewTicket } from '@/components/tickets/NewTicket'
import { Button, Menu, MenuItem, MenuLabel, MenuLine } from '@/components/ui'
import { useSession } from '@/context/session'
import { useTheme } from '@/context/theme'
import { useAction, useDebounced, useGet, useSocket } from '@/hooks'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { ago, human, initials } from '@/lib/format'
import type { Note, Page } from '@/lib/types'
import { useDemo, type DemoRole } from '@/hooks/useDemo'
import { inside, MAIN, SETTINGS_ITEM, type NavItem } from './nav'

export const Logo = () => <span className="flex items-center gap-2.5 text-lg font-extrabold tracking-tight"><img src="/favicon.svg" alt="" className="size-8" />SupportIQ</span>

export function noteLink(n: Pick<Note, 'resource_type' | 'resource_id'>, portal = false) {
  if (n.resource_type === 'ticket') return `${portal ? '/portal' : ''}/tickets/${n.resource_id}`
  return n.resource_type === 'incident' ? `/incidents/${n.resource_id}` : '/notifications'
}

function NavList({ items, onGo }: { items: NavItem[]; onGo?: () => void }) {
  const { pathname } = useLocation()
  return <ul className="grid gap-1">{items.map(({ to, label, icon: I, also = [] }) => { const on = [to, ...also].some((p) => inside(pathname, p)); return <li key={to}><Link to={to} onClick={onGo} aria-current={on ? 'page' : undefined} className={cn(
    'flex min-h-11 items-center gap-3 rounded-md px-3 text-[15px] font-semibold transition-colors', on ? 'bg-primary text-on-primary' : 'text-secondary hover:bg-muted')}><I className="size-[18px] shrink-0" aria-hidden />{label}</Link></li> })}</ul>
}
function Sidebar({ onGo }: { onGo?: () => void }) {
  const { can, me } = useSession()
  const ok = (n: NavItem) => !n.need || can(n.need)
  return <nav aria-label="Main" className="flex min-h-full flex-col justify-between gap-6 p-3">
    {me?.organization ? <NavList items={MAIN.filter(ok)} onGo={onGo} /> : <span />}
    <div className="border-t pt-3"><NavList items={[SETTINGS_ITEM]} onGo={onGo} /></div>
  </nav>
}

type Hits = Record<'tickets' | 'customers' | 'incidents' | 'articles', { id: string; title: string; sub: string }[] | undefined>
const WHERE = { tickets: '/tickets/', customers: '/customers/', incidents: '/incidents/', articles: '/knowledge/' } as const

function GlobalSearch({ portal }: { portal?: boolean }) {
  const [q, setQ] = useState(''), [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null), input = useRef<HTMLInputElement>(null)
  const term = useDebounced(q.trim(), 250)
  const r = useGet<Hits>(term.length > 1 ? `/search?q=${encodeURIComponent(term)}` : null)
  const go = useNavigate()
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); input.current?.focus() } }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
  const groups = Object.entries(r.data ?? {}).filter(([, v]) => v?.length) as [keyof typeof WHERE, { id: string; title: string; sub: string }[]][]
  const close = () => { setOpen(false); setQ('') }
  return <div ref={box} className="relative min-w-0 flex-1 md:max-w-xl" onBlur={(e) => { if (!box.current?.contains(e.relatedTarget)) setOpen(false) }} onKeyDown={(e) => { if (e.key === 'Escape') { setOpen(false); input.current?.focus() } }}>
    <Search className="pointer-events-none absolute top-1/2 left-3 size-[18px] -translate-y-1/2 text-muted-foreground" aria-hidden />
    <input ref={input} type="search" value={q} onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)} aria-label="Search everything" placeholder={portal ? 'Search tickets and articles' : 'Search tickets, people, articles'}
      onKeyDown={(e) => { if (e.key === 'Enter' && q.trim() && !portal) { go(`/tickets?q=${encodeURIComponent(q.trim())}`); close() } }} className="min-h-11 w-full rounded-md border border-input/60 bg-background pr-3 pl-10 text-[15px] placeholder:text-muted-foreground" />
    {open && term.length > 1 && <div className="absolute inset-x-0 top-full z-40 mt-1.5 max-h-[70dvh] overflow-y-auto rounded-md border bg-card p-2 shadow-lg">
      {r.isPending ? <p role="status" className="p-3 text-muted-foreground">Searching</p> : r.error ? <p role="alert" className="p-3">Search is not available right now.</p> : groups.length === 0 ? <p className="p-3 text-muted-foreground">Nothing matches “{term}”.</p> :
        groups.map(([k, items]) => <div key={k} className="pb-1"><p className="px-2 py-1 text-sm font-semibold text-muted-foreground">{human(k)}</p>{items.map((h) =>
          <Link key={h.id} to={(portal ? '/portal' : '') + WHERE[k] + h.id} onClick={close} className="block rounded px-2 py-2 hover:bg-muted"><span className="block truncate font-semibold">{h.title}</span><span className="block truncate text-sm text-muted-foreground">{h.sub}</span></Link>)}</div>)}
    </div>}</div>
}

function Notifications({ portal }: { portal?: boolean }) {
  const { me } = useSession()
  const qc = useQueryClient()
  const r = useGet<Page<Note> & { unread: number }>('/notifications?page_size=8', { refetchInterval: 120_000 })
  useSocket(me?.membership ? '/ws/notifications' : null, (m) => { toast(m.title, { description: m.message }); void qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('/notifications') || String(q.queryKey[0]).startsWith('/analytics/dashboard') }) })
  const all = useAction(() => api.post('/notifications/read-all'))
  const read = useAction((id: string) => api.patch(`/notifications/${id}/read`), { quiet: true })
  const go = useNavigate()
  const n = r.data?.unread ?? 0
  return <Menu className="w-[min(380px,calc(100vw-16px))]" trigger={<Button variant="ghost" size="icon" aria-label={n ? `Notifications, ${n} unread` : 'Notifications'} className="relative"><Bell />{n > 0 && <span aria-hidden className="absolute top-1 right-0.5 min-w-5 rounded-full bg-destructive px-1 text-center text-xs leading-5 font-bold text-on-destructive">{n > 99 ? '99+' : n}</span>}</Button>}>
    <MenuLabel>{n ? `${n} unread` : 'No unread notifications'}</MenuLabel>
    <div className="max-h-[55dvh] overflow-y-auto">{r.data?.items.map((x) => <MenuItem key={x.id} className="items-start py-2" onSelect={() => { if (!x.is_read) read.mutate(x.id); go(noteLink(x, portal)) }}>
      <span aria-hidden className={cn('mt-2 size-2 shrink-0 rounded-full', x.is_read ? 'bg-transparent' : 'bg-accent')} /><span className="min-w-0"><span className="block font-semibold">{!x.is_read && <span className="sr-only">Unread. </span>}{x.title}</span><span className="line-clamp-1 text-sm text-muted-foreground">{x.message}</span><span className="text-sm text-muted-foreground">{ago(x.created_at)}</span></span></MenuItem>)}</div>
    <MenuLine />{n > 0 && <MenuItem onSelect={() => all.mutate()}><Check />Mark all as read</MenuItem>}<MenuItem onSelect={() => go(portal ? '/portal/notifications' : '/notifications')}><Bell />See all and preferences</MenuItem></Menu>
}

function OrgSwitcher() {
  const { me, switchTo } = useSession()
  const go = useNavigate()
  if (!me?.organization) return null
  const label = <><Building2 aria-hidden /><span className="max-w-40 truncate">{me.organization.name}</span></>
  if (me.organizations.length < 2) return <span className="hidden min-h-11 items-center gap-2 px-2 font-semibold xl:flex [&_svg]:size-[18px]">{label}</span>
  return <Menu align="start" trigger={<Button className="max-lg:hidden" aria-label={`Organization: ${me.organization.name}. Change`}>{label}<ChevronsUpDown aria-hidden /></Button>}>{me.organizations.map((o) =>
    <MenuItem key={o.id} onSelect={() => { if (o.id !== me.organization?.id) switchTo(o.id).then(() => go('/dashboard'), () => toast.error('Could not switch organization.')) }}>{o.id === me.organization?.id ? <Check /> : <span className="size-[18px]" />}<span>{o.name}<span className="block text-sm text-muted-foreground">{human(o.role)}</span></span></MenuItem>)}</Menu>
}

const ROLES: [DemoRole, string][] = [['customer', 'Customer'], ['agent', 'Support agent'], ['admin', 'Administrator']]
function UserMenu({ portal }: { portal?: boolean }) {
  const { me, signOut, switchTo } = useSession()
  const go = useNavigate(), demo = useDemo()
  if (!me) return null
  const mine = { requester: 'customer', agent: 'agent', owner: 'admin' }[me.membership?.role ?? '']
  return <Menu trigger={<button type="button" aria-label={`${initials(me.user.full_name)}: Account menu for ${me.user.full_name}`} className="grid size-11 shrink-0 place-items-center"><span aria-hidden className="grid size-9 place-items-center rounded-full bg-primary text-sm font-bold text-on-primary">{initials(me.user.full_name)}</span></button>}>
    <MenuLabel><span className="block font-semibold text-foreground">{me.user.full_name}</span>{me.membership ? human(me.membership.role === 'requester' ? 'customer' : me.membership.role) : 'Platform administrator'}</MenuLabel><MenuLine />
    <MenuItem onSelect={() => go(portal ? '/portal/profile' : '/profile')}><UserRound />Profile and password</MenuItem>
    {!portal && me.organization && <MenuItem onSelect={() => go('/help')}><HelpCircle />Help center</MenuItem>}
    {demo.on && <><MenuLine /><MenuLabel>Switch role</MenuLabel>{ROLES.filter(([r]) => r !== mine).map(([r, l]) => <MenuItem key={r} onSelect={() => demo.enter.mutate(r)}><Users />{l}</MenuItem>)}</>}
    {me.organizations.length > 1 && <><MenuLine /><MenuLabel>Organizations</MenuLabel>{me.organizations.filter((o) => o.id !== me.organization?.id).map((o) => <MenuItem key={o.id} onSelect={() => void switchTo(o.id).then(() => go('/dashboard'))}><Building2 />{o.name}</MenuItem>)}</>}
    <MenuLine /><MenuItem onSelect={() => void signOut().then(() => go('/'))}><LogOut />Sign out</MenuItem></Menu>
}
function ThemeButton() {
  const { dark, toggle } = useTheme()
  return <Button variant="ghost" size="icon" onClick={toggle} aria-label={dark ? 'Use light theme' : 'Use dark theme'}>{dark ? <Sun /> : <Moon />}</Button>
}

const Skip = () => <a href="#main" className="sr-only z-50 rounded bg-card px-4 py-3 font-semibold focus:not-sr-only focus:fixed focus:top-2 focus:left-2">Skip to content</a>

export function StaffShell() {
  const [nav, setNav] = useState(false), [create, setCreate] = useState(false)
  const { me, can } = useSession()
  const at = useLocation()
  useEffect(() => { document.getElementById('main')?.scrollTo?.(0, 0) }, [at.pathname])
  const org = !!me?.organization
  return <div className="flex h-dvh overflow-hidden"><Skip />
    <aside className="hidden w-64 shrink-0 flex-col border-r bg-card lg:flex"><Link to="/dashboard" className="flex h-16 shrink-0 items-center border-b px-5"><Logo /></Link><div className="flex-1 overflow-y-auto"><Sidebar /></div></aside>
    <D.Root open={nav} onOpenChange={setNav}><D.Portal><D.Overlay className="fixed inset-0 z-40 bg-black/50 lg:hidden" /><D.Content aria-describedby="" className="fixed inset-y-0 left-0 z-50 w-72 max-w-[88vw] overflow-y-auto border-r bg-card lg:hidden">
      <div className="flex h-16 items-center justify-between border-b pr-2 pl-5"><D.Title asChild><span><Logo /></span></D.Title><D.Close asChild><Button variant="ghost" size="icon" aria-label="Close menu"><X /></Button></D.Close></div><Sidebar onGo={() => setNav(false)} /></D.Content></D.Portal></D.Root>
    <div className="flex min-w-0 flex-1 flex-col">
      <header className="flex h-16 shrink-0 items-center gap-1 border-b bg-card px-2 sm:gap-2 sm:px-4"><Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu" onClick={() => setNav(true)}><MenuIcon /></Button>
        {org && <><OrgSwitcher /><GlobalSearch /></>}<span className="flex-1 max-sm:hidden" />
        {can('ticket.create') && <Button variant="primary" onClick={() => setCreate(true)} aria-label="Create ticket" className="max-sm:w-11 max-sm:px-0"><Plus aria-hidden /><span className="max-sm:hidden">Create ticket</span></Button>}
        {org && <Notifications />}<span className="max-sm:hidden"><ThemeButton /></span><UserMenu /></header>
      <main id="main" tabIndex={-1} className="relative flex-1 overflow-y-auto outline-none"><div className="mx-auto max-w-[1500px] p-4 sm:p-6">{SETTINGS_ITEM.also!.some((p) => inside(at.pathname, p)) && <Link to="/settings" className="-mt-2 mb-1 inline-flex min-h-11 items-center gap-2 font-semibold text-accent hover:underline"><ArrowLeft className="size-4" aria-hidden />Settings</Link>}<Outlet /></div></main></div>
    {create && <NewTicket onClose={() => setCreate(false)} />}</div>
}

export function PortalShell() {
  const { me } = useSession()
  const link = ({ isActive }: { isActive: boolean }) => cn('flex min-h-11 items-center gap-2 border-b-[3px] px-2 font-semibold whitespace-nowrap', isActive ? 'border-accent' : 'border-transparent text-muted-foreground hover:text-foreground')
  return <div className="min-h-dvh"><Skip />
    <header className="border-b bg-card"><div className="mx-auto max-w-5xl px-4"><div className="flex h-16 items-center gap-1 sm:gap-2"><Link to="/portal" className="mr-2 max-sm:[&_span]:text-[0px] max-sm:[&_span]:gap-0"><Logo /></Link><GlobalSearch portal /><span className="flex-1 max-sm:hidden" /><Notifications portal /><ThemeButton /><UserMenu portal /></div>
      <nav aria-label="Portal" className="flex gap-3 overflow-x-auto"><NavLink to="/portal" end className={link}>My tickets</NavLink><NavLink to="/portal/new" className={link}><Plus className="size-4 max-sm:hidden" aria-hidden />New ticket</NavLink><NavLink to="/portal/articles" className={link}><BookOpen className="size-4 max-sm:hidden" aria-hidden />Help articles</NavLink></nav></div></header>
    <main id="main" tabIndex={-1} className="mx-auto max-w-5xl px-4 py-6 outline-none"><p className="mb-4 text-sm text-muted-foreground">Support by {me?.organization?.name}</p><Outlet /></main></div>
}
