import { useQueryClient } from '@tanstack/react-query'
import { Component, lazy, Suspense, type ReactNode } from 'react'
import { Link, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { PortalShell, StaffShell } from '@/components/layout/Shell'
import { Button, Card, Empty, Loading } from '@/components/ui'
import { homeOf, useSession } from '@/context/session'
import { DEMO_BUILD, useDemo } from '@/hooks/useDemo'
import * as Auth from '@/pages/auth'

const page = <K extends string>(load: () => Promise<{ [P in K]: React.ComponentType<never> }>, k: K) => lazy(async () => ({ default: (await load())[k] as React.ComponentType<Record<string, unknown>> }))
const Overview = page(() => import('@/pages/Overview'), 'default'), Tickets = page(() => import('@/pages/Tickets'), 'default'), TicketPage = page(() => import('@/pages/TicketPage'), 'default'), Incidents = page(() => import('@/pages/Incidents'), 'default'), IncidentPage = page(() => import('@/pages/Incidents'), 'IncidentPage')
const Customers = page(() => import('@/pages/Customers'), 'default'), CustomerPage = page(() => import('@/pages/Customers'), 'CustomerPage'), Agents = page(() => import('@/pages/People'), 'default'), AgentPage = page(() => import('@/pages/People'), 'AgentPage'), Teams = page(() => import('@/pages/People'), 'Teams'), TeamPage = page(() => import('@/pages/People'), 'TeamPage')
const Sla = page(() => import('@/pages/Sla'), 'default'), Knowledge = page(() => import('@/pages/Knowledge'), 'default'), ArticlePage = page(() => import('@/pages/Knowledge'), 'ArticlePage'), NewArticle = page(() => import('@/pages/Knowledge'), 'NewArticle'), Automation = page(() => import('@/pages/Automation'), 'default'), Assistant = page(() => import('@/pages/Assistant'), 'default'), Analytics = page(() => import('@/pages/Analytics'), 'default')
const admin = () => import('@/pages/admin'), SettingsHub = page(() => import('@/pages/Settings'), 'default'), OrganizationSettings = page(admin, 'OrganizationSettings'), UsersPage = page(admin, 'UsersPage'), RolesPage = page(admin, 'RolesPage'), Integrations = page(admin, 'Integrations'), AuditPage = page(admin, 'AuditPage'), Billing = page(admin, 'Billing'), Platform = page(admin, 'Platform')
const account = () => import('@/pages/Account'), NotificationsPage = page(account, 'NotificationsPage'), Profile = page(account, 'Profile'), Help = page(account, 'Help')
const portal = () => import('@/pages/portal'), PortalHome = page(portal, 'PortalHome'), PortalNew = page(portal, 'PortalNew'), PortalTicket = page(portal, 'PortalTicket'), PortalArticles = page(portal, 'PortalArticles'), PortalArticle = page(portal, 'PortalArticle')

class Boundary extends Component<{ children: ReactNode; at: string }, { bad: boolean }> {
  state = { bad: false }
  static getDerivedStateFromError() { return { bad: true } }
  componentDidUpdate(p: { at: string }) { if (p.at !== this.props.at && this.state.bad) this.setState({ bad: false }) }
  render() { return this.state.bad ? <Card><Empty title="This page stopped working" text="Your data is safe. Reload the page to continue."><Button variant="primary" onClick={() => location.reload()}>Reload</Button></Empty></Card> : this.props.children }
}
const Content = () => { const { pathname } = useLocation(); return <Boundary at={pathname}><Suspense fallback={<Loading rows={8} />}><Outlet /></Suspense></Boundary> }
/** Hides pages a role cannot use. The backend enforces the same rule on every request. */
function Need({ p }: { p: string }) { const { can } = useSession(); return can(p) ? <Outlet /> : <Card><Empty title="Your role does not include this page" text="Ask an administrator if you need access."><Button asChild><Link to="/dashboard">Go to the dashboard</Link></Button></Empty></Card> }
const Missing = ({ home }: { home: string }) => <Card><Empty title="This page does not exist" text="The address may be wrong, or the page was moved."><Button asChild><Link to={home}>Go back home</Link></Button></Empty></Card>

export default function App() {
  const { me, loading } = useSession(), demo = useDemo(), store = useQueryClient(), start = useLocation().pathname === '/'
  // The front door. In a demo it always opens, even for a visitor who picked a role earlier.
  if (start && (DEMO_BUILD || !loading) && (!me || demo.on)) return <Auth.Welcome />
  if (start && me && !demo.checking) return <Navigate to={homeOf(me)} replace />
  // Just signed in: the session is stored, but this component has not been told yet. Wait instead of sending the person away.
  const arriving = !me && !!store.getQueryData(['me'])
  if (loading || start || arriving) return <div className="mx-auto max-w-3xl px-5 pt-24">{demo.waking && <p role="status" className="mb-6 text-lg font-semibold">Starting the server. This takes about a minute.</p>}<Loading rows={6} /></div>
  const open = <><Route path="/reset-password" element={<Auth.Reset />} /><Route path="/accept-invite" element={<Auth.AcceptInvite />} /></>
  if (!me) return <Routes>{open}<Route path="/register" element={<Auth.Register />} /><Route path="/forgot-password" element={<Auth.Forgot />} /><Route path="/login" element={<Auth.Login />} />{/* The demo forgets sessions when its server restarts, and a role is chosen, not typed. */}<Route path="*" element={demo.on ? <Navigate to="/" replace /> : <Auth.Login />} /></Routes>
  if (me.membership?.role === 'requester') return <Routes>{open}<Route element={<PortalShell />}><Route element={<Content />}>
    <Route path="/portal" element={<PortalHome />} /><Route path="/portal/new" element={<PortalNew />} /><Route path="/portal/tickets/:id" element={<PortalTicket />} /><Route path="/portal/articles" element={<PortalArticles />} /><Route path="/portal/articles/:id" element={<PortalArticle />} /><Route path="/portal/notifications" element={<NotificationsPage portal />} /><Route path="/portal/profile" element={<Profile />} /><Route path="/portal/*" element={<Missing home="/portal" />} /><Route path="*" element={<Navigate to="/portal" replace />} /></Route></Route></Routes>
  return <Routes>{open}<Route element={<StaffShell />}><Route element={<Content />}>
    {me.organization && <Route path="/dashboard" element={<Overview />} />}{['/login', '/register', '/forgot-password'].map((p) => <Route key={p} path={p} element={<Navigate to={homeOf(me)} replace />} />)}<Route path="/settings" element={<SettingsHub />} /><Route path="/profile" element={<Profile />} />{me.user.is_platform_admin && <Route path="/platform" element={<Platform />} />}
    {me.organization && <><Route path="/notifications" element={<NotificationsPage />} /><Route path="/help" element={<Help />} />
      <Route element={<Need p="ticket.view" />}><Route path="/queue" element={<Tickets key="queue" mode="queue" />} /><Route path="/tickets" element={<Tickets key="all" />} /><Route path="/requests" element={<Tickets key="requests" mode="requests" />} /><Route path="/tickets/:id" element={<TicketPage />} /></Route>
      <Route element={<Need p="incident.view" />}><Route path="/incidents" element={<Incidents />} /><Route path="/incidents/:id" element={<IncidentPage />} /></Route><Route element={<Need p="customer.view" />}><Route path="/customers" element={<Customers />} /><Route path="/customers/:id" element={<CustomerPage />} /></Route>
      <Route element={<Need p="agent.view" />}><Route path="/agents" element={<Agents />} /><Route path="/agents/:id" element={<AgentPage />} /><Route path="/teams" element={<Teams />} /><Route path="/teams/:id" element={<TeamPage />} /></Route><Route element={<Need p="sla.view" />}><Route path="/sla" element={<Sla />} /></Route>
      <Route element={<Need p="kb.view" />}><Route path="/knowledge" element={<Knowledge />} /><Route path="/knowledge/new" element={<NewArticle />} /><Route path="/knowledge/:id" element={<ArticlePage />} /></Route><Route element={<Need p="automation.view" />}><Route path="/automation" element={<Automation />} /></Route><Route element={<Need p="ai.use" />}><Route path="/assistant" element={<Assistant />} /></Route><Route element={<Need p="analytics.view" />}><Route path="/analytics" element={<Analytics />} /></Route>
      <Route element={<Need p="org.manage" />}><Route path="/settings/organization" element={<OrganizationSettings />} /></Route><Route element={<Need p="user.manage" />}><Route path="/settings/users" element={<UsersPage />} /></Route><Route element={<Need p="role.manage" />}><Route path="/settings/roles" element={<RolesPage />} /></Route><Route element={<Need p="integration.manage" />}><Route path="/settings/integrations" element={<Integrations />} /></Route><Route element={<Need p="audit.view" />}><Route path="/settings/audit" element={<AuditPage />} /></Route><Route element={<Need p="billing.manage" />}><Route path="/settings/billing" element={<Billing />} /></Route></>}
    <Route path="*" element={<Missing home={homeOf(me)} />} /></Route></Route></Routes>
}
