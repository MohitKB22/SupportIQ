import { ArrowRight, Headphones, LifeBuoy, Loader2, ShieldCheck, type LucideIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { z } from 'zod'
import { Logo } from '@/components/layout/Shell'
import { Button, Field, Input } from '@/components/ui'
import { homeOf, useSession } from '@/context/session'
import { applyErrors, useAction, useTitle, useZodForm } from '@/hooks'
import { useDemo, type DemoRole } from '@/hooks/useDemo'
import { api } from '@/lib/api'

const email = z.email('Enter a valid email address'), password = z.string().min(10, 'Use at least 10 characters').refine((v) => /[a-z]/i.test(v) && /[^a-z]/i.test(v), 'Mix letters with numbers or symbols'), name = z.string().trim().min(2, 'Enter at least 2 characters')
const Frame = ({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) => <main className="grid min-h-dvh lg:grid-cols-[1fr_1.1fr]"><div className="flex flex-col justify-center px-5 py-10"><div className="mx-auto w-full max-w-sm"><Link to="/" aria-label="SupportIQ, back to the start" className="inline-block"><Logo /></Link><h1 className="mt-8 text-2xl font-extrabold tracking-tight">{title}</h1>{sub && <p className="mt-1 text-muted-foreground">{sub}</p>}<div className="mt-6">{children}</div></div></div>
  <aside className="hidden flex-col justify-center bg-[#0f172a] px-14 text-white lg:flex"><p className="max-w-lg text-4xl leading-tight font-extrabold tracking-tight">Every request, owner and deadline in one queue</p><ul className="mt-8 grid max-w-md gap-4 text-lg text-slate-300"><li>See which tickets run out of time first</li><li>Get suggested fixes with their sources</li><li>Let customers follow their own requests</li></ul></aside></main>
const Problem = ({ text }: { text: string | null }) => (text ? <p role="alert" className="rounded-md bg-bad-soft px-3 py-2.5 font-medium text-bad-ink">{text}</p> : null)

const ROLES: { key: DemoRole; title: string; text: string; icon: LucideIcon }[] = [
  { key: 'customer', title: 'Customer', text: 'Open a ticket, follow its progress and read help articles.', icon: LifeBuoy },
  { key: 'agent', title: 'Support agent', text: 'Work through your queue, reply and meet every deadline.', icon: Headphones },
  { key: 'admin', title: 'Administrator', text: 'See the whole picture and set up teams, SLAs and rules.', icon: ShieldCheck },
]
export function Welcome() {
  useTitle('Welcome')
  const demo = useDemo(), go = useNavigate(), { me } = useSession()
  return <main className="flex min-h-dvh flex-col bg-[#0f172a] text-white"><div className="mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center px-5 py-10 sm:px-8"><Logo />
    <h1 className="mt-10 max-w-2xl text-4xl leading-[1.1] font-extrabold tracking-tight sm:text-5xl">Welcome to SupportIQ</h1><p className="mt-4 max-w-xl text-lg text-slate-300">IT support in one place: every request, who owns it, and how long is left to solve it.</p>
    <h2 className="mt-12 text-xl font-bold">Choose your role</h2><ul className="mt-4 grid gap-4 md:grid-cols-3">{ROLES.map(({ key, title, text, icon: I }) => { const busy = demo.enter.isPending && demo.enter.variables === key; return <li key={key}><button type="button" disabled={demo.enter.isPending} aria-busy={busy} onClick={() => (demo.on ? demo.enter.mutate(key) : go('/login'))} className="group flex h-full w-full flex-col items-start rounded-lg border border-slate-700 bg-slate-800/70 p-5 text-left transition-colors hover:border-sky-400 hover:bg-slate-800 disabled:opacity-60"><I className="size-7 text-sky-400" aria-hidden /><span className="mt-4 text-xl font-bold">{title}</span><span className="mt-1 flex-1 text-slate-300">{text}</span><span className="mt-5 flex items-center gap-2 font-semibold text-sky-300">{busy ? (demo.waking ? 'Starting the server' : 'Opening') : demo.on ? 'Open workspace' : 'Sign in'}<ArrowRight className="size-4 transition-transform group-hover:translate-x-1" aria-hidden /></span></button></li> })}</ul>
    {demo.waking && <p role="status" className="mt-6 flex items-center gap-3 rounded-md bg-slate-800 px-4 py-3 text-slate-200"><Loader2 className="size-5 shrink-0 animate-spin text-sky-400" aria-hidden />{demo.enter.isPending ? 'Your workspace opens by itself as soon as the server is ready.' : 'The demo server is waking up. You can choose a role now.'} This takes about a minute.</p>}
    <p className="mt-8 flex flex-wrap items-center gap-x-6 text-slate-300">{demo.on && <span className="py-2">These roles open sample data, which resets regularly.</span>}{me ? <Link to={homeOf(me)} className="py-2 font-semibold text-white underline underline-offset-4">Continue as {me.user.full_name}</Link> : <><Link to="/login" className="py-2 font-semibold text-white underline underline-offset-4">Sign in with your account</Link><Link to="/register" className="py-2 font-semibold text-white underline underline-offset-4">Create an organization</Link></>}</p></div></main>
}
export function Login() {
  useTitle('Sign in')
  const { reload } = useSession(), [bad, setBad] = useState<string | null>(null), f = useZodForm(z.object({ email, password: z.string().min(1, 'Enter your password') }), { email: '', password: '' }), e = f.formState.errors
  const go = useAction((v: object) => api.post('/auth/login', v), { quiet: true, then: () => void reload() })
  return <Frame title="Sign in"><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => { setBad(null); go.mutate(v, { onError: (x) => setBad(applyErrors(x, f.setError, ['email', 'password'])) }) })}><Problem text={bad} /><Field label="Email" error={e.email?.message}>{(a) => <Input type="email" autoComplete="email" autoFocus {...f.register('email')} {...a} />}</Field><Field label="Password" error={e.password?.message}>{(a) => <Input type="password" autoComplete="current-password" {...f.register('password')} {...a} />}</Field><Button type="submit" variant="primary" busy={go.isPending}>Sign in</Button>
    <p className="flex flex-wrap justify-between gap-2"><Link to="/forgot-password" className="py-2 font-semibold text-accent hover:underline">Forgot password?</Link><Link to="/register" className="py-2 font-semibold text-accent hover:underline">Create an organization</Link></p></form></Frame>
}
export function Register() {
  useTitle('Create an organization')
  const { reload } = useSession(), [bad, setBad] = useState<string | null>(null), f = useZodForm(z.object({ full_name: name, email, organization_name: name, password }), { full_name: '', email: '', organization_name: '', password: '' }), e = f.formState.errors
  const go = useAction((v: object) => api.post('/auth/register', { ...v, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone }), { quiet: true, then: () => void reload() })
  return <Frame title="Create your organization" sub="You become its owner and can invite your team next."><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => { setBad(null); go.mutate(v, { onError: (x) => setBad(applyErrors(x, f.setError, Object.keys(v))) }) })}><Problem text={bad} /><Field label="Your name" error={e.full_name?.message}>{(a) => <Input autoComplete="name" autoFocus {...f.register('full_name')} {...a} />}</Field><Field label="Work email" error={e.email?.message}>{(a) => <Input type="email" autoComplete="email" {...f.register('email')} {...a} />}</Field><Field label="Organization name" error={e.organization_name?.message}>{(a) => <Input autoComplete="organization" {...f.register('organization_name')} {...a} />}</Field><Field label="Password" error={e.password?.message} hint="At least 10 characters, with letters and a number or symbol">{(a) => <Input type="password" autoComplete="new-password" {...f.register('password')} {...a} />}</Field><Button type="submit" variant="primary" busy={go.isPending}>Create organization</Button><p><Link to="/login" className="py-2 font-semibold text-accent hover:underline">I already have an account</Link></p></form></Frame>
}
export function Forgot() {
  useTitle('Reset password')
  const f = useZodForm(z.object({ email }), { email: '' }), go = useAction((v: object) => api.post<{ message: string }>('/auth/forgot-password', v))
  return <Frame title="Reset your password">{go.data ? <div className="grid gap-4"><p role="status">{go.data.message}</p><Link to="/login" className="font-semibold text-accent hover:underline">Back to sign in</Link></div> : <form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => go.mutate(v))}><Field label="Email" error={f.formState.errors.email?.message}>{(a) => <Input type="email" autoComplete="email" autoFocus {...f.register('email')} {...a} />}</Field><Button type="submit" variant="primary" busy={go.isPending}>Send reset link</Button><Link to="/login" className="font-semibold text-accent hover:underline">Back to sign in</Link></form>}</Frame>
}
export function Reset() {
  useTitle('Choose a new password')
  const [p] = useSearchParams(), nav = useNavigate(), [bad, setBad] = useState<string | null>(null), f = useZodForm(z.object({ password }), { password: '' }), go = useAction((v: object) => api.post('/auth/reset-password', { ...v, token: p.get('token') ?? '' }), { quiet: true, done: 'Password changed. Sign in with it now.', then: () => nav('/login') })
  return <Frame title="Choose a new password"><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => go.mutate(v, { onError: (x) => setBad(applyErrors(x, f.setError, ['password'])) }))}><Problem text={bad} /><Field label="New password" error={f.formState.errors.password?.message} hint="At least 10 characters, with letters and a number or symbol">{(a) => <Input type="password" autoComplete="new-password" autoFocus {...f.register('password')} {...a} />}</Field><Button type="submit" variant="primary" busy={go.isPending}>Save password</Button></form></Frame>
}
export function AcceptInvite() {
  useTitle('Accept invitation')
  const { reload } = useSession(), nav = useNavigate(), [p] = useSearchParams(), [bad, setBad] = useState<string | null>(null), f = useZodForm(z.object({ full_name: name, password: z.string().min(1, 'Enter a password') }), { full_name: '', password: '' }), e = f.formState.errors
  const go = useAction((v: object) => api.post('/auth/accept-invite', { ...v, token: p.get('token') ?? '' }), { quiet: true, then: () => void reload().then(() => nav('/')) })
  return <Frame title="Join your team" sub="If you already use SupportIQ, enter your current password."><form noValidate className="grid gap-4" onSubmit={f.handleSubmit((v) => { setBad(null); go.mutate(v, { onError: (x) => setBad(applyErrors(x, f.setError, Object.keys(v))) }) })}><Problem text={bad} /><Field label="Your name" error={e.full_name?.message}>{(a) => <Input autoComplete="name" autoFocus {...f.register('full_name')} {...a} />}</Field><Field label="Password" error={e.password?.message} hint="New here? Use at least 10 characters, with letters and a number or symbol">{(a) => <Input type="password" autoComplete="new-password" {...f.register('password')} {...a} />}</Field><Button type="submit" variant="primary" busy={go.isPending}>Join</Button></form></Frame>
}
