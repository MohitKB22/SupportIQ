import { Activity, BarChart3, Bell, BookOpen, Bot, Building2, CreditCard, Headphones, HelpCircle, KeyRound, LayoutDashboard, Plug, ScrollText, Settings, Ticket, Timer, UserRound, Users, UsersRound, Zap, type LucideIcon } from 'lucide-react'

/** `also` lists pages that belong to the same item, so it stays marked while you are on them. */
export type NavItem = { to: string; label: string; icon: LucideIcon; need?: string; also?: string[] }
export type SettingsItem = NavItem & { text: string }

/** The daily work. Everything people set up once lives in Settings. */
export const MAIN: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/tickets', label: 'Tickets', icon: Ticket, need: 'ticket.view', also: ['/queue', '/requests', '/incidents'] },
  { to: '/customers', label: 'Customers', icon: Building2, need: 'customer.view' },
  { to: '/knowledge', label: 'Knowledge Base', icon: BookOpen, need: 'kb.view' },
  { to: '/assistant', label: 'AI Assistant', icon: Bot, need: 'ai.use' },
  { to: '/analytics', label: 'Reports', icon: BarChart3, need: 'analytics.view' },
]
export const TICKET_NAV: Pick<NavItem, 'to' | 'label' | 'need'>[] = [
  { to: '/tickets', label: 'All tickets' }, { to: '/queue', label: 'My queue' }, { to: '/requests', label: 'Service requests' }, { to: '/incidents', label: 'Incidents', need: 'incident.view' },
]
export const SETTINGS: { title: string; items: SettingsItem[] }[] = [
  { title: 'Support team', items: [
    { to: '/agents', label: 'Support Agents', icon: Headphones, need: 'agent.view', text: 'Workload and results for each person' },
    { to: '/teams', label: 'Teams', icon: UsersRound, need: 'agent.view', text: 'Who shares which ticket queue' },
    { to: '/sla', label: 'SLA Management', icon: Timer, need: 'sla.view', text: 'Reply and resolution times, working hours, holidays' },
    { to: '/automation', label: 'Automation', icon: Zap, need: 'automation.view', text: 'Rules that act on tickets for you' },
  ] },
  { title: 'Organization', items: [
    { to: '/settings/organization', label: 'Organization Settings', icon: Settings, need: 'org.manage', text: 'Name, time zone, categories, AI suggestions' },
    { to: '/settings/users', label: 'User Management', icon: Users, need: 'user.manage', text: 'Invite people and change their roles' },
    { to: '/settings/roles', label: 'Roles & Permissions', icon: KeyRound, need: 'role.manage', text: 'What managers and agents may do' },
    { to: '/settings/integrations', label: 'Integrations', icon: Plug, need: 'integration.manage', text: 'AI, email, file storage, access tokens' },
    { to: '/settings/audit', label: 'Audit Logs', icon: ScrollText, need: 'audit.view', text: 'Who changed what, and when' },
    { to: '/settings/billing', label: 'Subscription & Billing', icon: CreditCard, need: 'billing.manage', text: 'Plan and seats' },
  ] },
  { title: 'You', items: [
    { to: '/profile', label: 'Profile', icon: UserRound, text: 'Your name and password' },
    { to: '/notifications', label: 'Notifications', icon: Bell, text: 'What you are told about, in the app or by email' },
    { to: '/help', label: 'Help Center', icon: HelpCircle, text: 'Short guides to daily tasks' },
  ] },
]
export const PLATFORM: SettingsItem = { to: '/platform', label: 'Platform', icon: Activity, text: 'Every organization on this installation' }
export const inside = (path: string, base: string) => path === base || (base !== '/' && path.startsWith(`${base}/`))
export const SETTINGS_ITEM: NavItem = { to: '/settings', label: 'Settings', icon: Settings, also: [...SETTINGS.flatMap((g) => g.items.map((i) => i.to)), PLATFORM.to] }
