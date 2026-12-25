/** shadcn/ui style building blocks on Radix, using the SupportIQ design tokens. */
import { cva, type VariantProps } from 'class-variance-authority'
import { AlertCircle, ChevronLeft, ChevronRight, Loader2, X, type LucideIcon } from 'lucide-react'
import { Dialog as D, DropdownMenu as M, Slot, Tabs as T } from 'radix-ui'
import { useId, type ComponentProps, type ReactNode } from 'react'
import { cn } from '@/lib/cn'
import { ApiError } from '@/lib/api'

const button = cva('inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 text-[15px] font-semibold whitespace-nowrap transition-colors duration-200 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-[18px] [&_svg]:shrink-0', {
  variants: {
    variant: {
      primary: 'bg-accent text-on-accent hover:bg-accent/90', dark: 'bg-primary text-on-primary hover:bg-primary/90', outline: 'border border-input/60 bg-card hover:bg-muted',
      ghost: 'hover:bg-muted', danger: 'bg-destructive text-on-destructive hover:bg-destructive/90', link: 'min-h-0 px-0 text-accent underline underline-offset-4',
    },
    size: { md: '', icon: 'w-11 px-0', sm: 'px-3 text-sm' },
  },
  defaultVariants: { variant: 'outline', size: 'md' },
})
export function Button({ variant, size, className, busy, asChild, children, ...p }: ComponentProps<'button'> & VariantProps<typeof button> & { busy?: boolean; asChild?: boolean }) {
  const C = asChild ? Slot.Root : 'button'
  return <C type={asChild ? undefined : 'button'} className={cn(button({ variant, size }), className)} disabled={busy || p.disabled} aria-busy={busy || undefined} {...p}>
    {asChild ? children : <>{busy && <Loader2 className="animate-spin" aria-hidden />}{children}</>}</C>
}

const control = 'w-full min-h-11 rounded-md border border-input bg-card px-3 text-[15px] placeholder:text-muted-foreground disabled:opacity-60 aria-invalid:border-destructive'
export const Input = ({ className, ...p }: ComponentProps<'input'>) => <input className={cn(control, className)} {...p} />
export const Textarea = ({ className, ...p }: ComponentProps<'textarea'>) => <textarea className={cn(control, 'py-2.5 leading-relaxed', className)} {...p} />
export const Select = ({ className, children, ...p }: ComponentProps<'select'>) => <select className={cn(control, 'pr-8', className)} {...p}>{children}</select>

/** Connects a label, its control, a hint and an error for screen readers. */
export function Field({ label, error, hint, children, className }: { label: string; error?: string; hint?: string; className?: string; children: (a: { id: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }) => ReactNode }) {
  const id = useId()
  return <div className={cn('grid content-start gap-1.5', className)}>
    <label htmlFor={id} className="text-sm font-semibold">{label}</label>
    {children({ id, 'aria-invalid': error ? true : undefined, 'aria-describedby': error || hint ? `${id}-note` : undefined })}
    {(error || hint) && <p id={`${id}-note`} role={error ? 'alert' : undefined} className={cn('text-sm', error ? 'font-medium text-bad-ink' : 'text-muted-foreground')}>{error ?? hint}</p>}
  </div>
}
export const Check = ({ label, className, ...p }: ComponentProps<'input'> & { label: ReactNode }) =>
  <label className={cn('flex min-h-11 items-center gap-3 text-[15px]', className)}><input type="checkbox" className="size-5 shrink-0 accent-[var(--accent)]" {...p} />{label}</label>

export function Card({ title, action, children, className, flush }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return <section className={cn('min-w-0 rounded-lg border bg-card', className)}>
    {title && <div className="flex min-h-14 flex-wrap items-center justify-between gap-2 border-b px-4 py-2"><h2 className="text-base font-bold">{title}</h2>{action}</div>}
    <div className={flush ? '' : 'p-4'}>{children}</div></section>
}
export function PageHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return <div className="mb-5 flex flex-wrap items-center justify-between gap-3"><div className="min-w-0"><h1 className="text-2xl font-extrabold tracking-tight">{title}</h1>{sub && <p className="mt-0.5 text-muted-foreground">{sub}</p>}</div>
    {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}</div>
}

const badge = cva('inline-flex max-w-full items-center gap-1.5 rounded px-2 py-0.5 text-sm font-semibold whitespace-nowrap [&_svg]:size-3.5 [&_svg]:shrink-0', {
  variants: { tone: { neutral: 'bg-muted text-foreground', accent: 'bg-accent-soft text-accent-ink', bad: 'bg-bad-soft text-bad-ink', warn: 'bg-warn-soft text-warn-ink', ok: 'bg-ok-soft text-ok-ink' } }, defaultVariants: { tone: 'neutral' },
})
export type Tone = NonNullable<VariantProps<typeof badge>['tone']>
export const Badge = ({ tone, icon: I, children, className }: { tone?: Tone; icon?: LucideIcon; children: ReactNode; className?: string }) => <span className={cn(badge({ tone }), className)}>{I && <I aria-hidden />}{children}</span>

/** Scrolls sideways inside its own box on small screens. */
export const Table = ({ head, children, label, min = 640 }: { head: ReactNode[]; children: ReactNode; label: string; min?: number }) =>
  <div className="relative overflow-x-auto" role="region" aria-label={label} tabIndex={0}><table className="w-full text-left text-[15px]" style={{ minWidth: min }}>
    <thead><tr className="border-b text-sm text-muted-foreground">{head.map((h, i) => <th key={i} scope="col" className="px-4 py-2.5 font-semibold whitespace-nowrap">{h}</th>)}</tr></thead>
    <tbody className="[&>tr:last-child]:border-0 [&>tr]:border-b [&_td]:px-4 [&_td]:py-2.5">{children}</tbody></table></div>

export function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (p: number) => void }) {
  const last = Math.max(1, Math.ceil(total / size))
  return <nav aria-label="Pages" className="flex flex-wrap items-center justify-between gap-2 border-t px-4 py-2 text-sm text-muted-foreground">
    <span>{total ? `${(page - 1) * size + 1} to ${Math.min(page * size, total)} of ${total}` : '0 results'}</span>
    <span className="flex items-center gap-2"><Button size="icon" variant="ghost" aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft /></Button>Page {page} of {last}
      <Button size="icon" variant="ghost" aria-label="Next page" disabled={page >= last} onClick={() => onPage(page + 1)}><ChevronRight /></Button></span></nav>
}

export function Dialog({ open, onClose, title, description, children, wide }: { open: boolean; onClose: () => void; title: string; description?: string; children: ReactNode; wide?: boolean }) {
  return <D.Root open={open} onOpenChange={(o) => !o && onClose()}><D.Portal><D.Overlay className="fixed inset-0 z-40 bg-black/50" />
    <D.Content aria-describedby={description ? undefined : ''} className={cn('fixed top-1/2 left-1/2 z-50 max-h-[92dvh] w-[calc(100vw-24px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-lg border bg-card p-5 shadow-xl', wide ? 'max-w-3xl' : 'max-w-lg')}>
      <div className="mb-4 flex items-start justify-between gap-3"><div><D.Title className="text-lg font-bold">{title}</D.Title>{description && <D.Description className="mt-1 text-muted-foreground">{description}</D.Description>}</div>
        <D.Close asChild><Button variant="ghost" size="icon" aria-label="Close" className="-mt-2 -mr-2"><X /></Button></D.Close></div>{children}</D.Content></D.Portal></D.Root>
}
export const Confirm = ({ open, onClose, onYes, title, text, yes, busy, danger = true }: { open: boolean; onClose: () => void; onYes: () => void; title: string; text: string; yes: string; busy?: boolean; danger?: boolean }) =>
  <Dialog open={open} onClose={onClose} title={title} description={text}><div className="flex flex-wrap justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button variant={danger ? 'danger' : 'primary'} busy={busy} onClick={onYes}>{yes}</Button></div></Dialog>

export const Menu = ({ trigger, children, align = 'end', className }: { trigger: ReactNode; children: ReactNode; align?: 'start' | 'end'; className?: string }) =>
  <M.Root><M.Trigger asChild>{trigger}</M.Trigger><M.Portal><M.Content align={align} sideOffset={6} collisionPadding={8} className={cn('z-50 min-w-52 rounded-md border bg-card p-1 shadow-lg', className)}>{children}</M.Content></M.Portal></M.Root>
export const MenuItem = ({ className, ...p }: ComponentProps<typeof M.Item>) => <M.Item className={cn('flex min-h-11 items-center gap-2.5 rounded px-3 text-[15px] outline-none data-highlighted:bg-muted [&_svg]:size-[18px]', className)} {...p} />
export const MenuLabel = ({ children }: { children: ReactNode }) => <M.Label className="px-3 py-2 text-sm text-muted-foreground">{children}</M.Label>
export const MenuLine = () => <M.Separator className="my-1 border-t" />

export function Tabs<K extends string>({ value, onChange, tabs, label, children }: { value: K; onChange: (v: K) => void; tabs: [K, ReactNode][]; label: string; children?: ReactNode }) {
  return <T.Root value={value} onValueChange={(v) => onChange(v as K)}><T.List aria-label={label} className="flex gap-1 relative overflow-x-auto border-b">
    {tabs.map(([k, l]) => <T.Trigger key={k} value={k} {...(children ? {} : { "aria-controls": undefined })} className="-mb-px min-h-11 border-b-[3px] border-transparent px-3 font-semibold whitespace-nowrap text-muted-foreground hover:text-foreground data-[state=active]:border-accent data-[state=active]:text-foreground">{l}</T.Trigger>)}</T.List>
    {children !== undefined && <T.Content value={value} className="pt-4 outline-none">{children}</T.Content>}</T.Root>
}

export const Loading = ({ rows = 5 }: { rows?: number }) => <div role="status" className="grid gap-3 p-4"><span className="sr-only">Loading</span>{Array.from({ length: rows }, (_, i) => <div key={i} className="h-9 animate-pulse rounded bg-muted" />)}</div>
export const Empty = ({ title, text, children, icon: I }: { title: string; text?: string; children?: ReactNode; icon?: LucideIcon }) =>
  <div className="grid justify-items-center gap-2 px-4 py-10 text-center">{I && <I className="size-7 text-muted-foreground" aria-hidden />}<p className="font-bold">{title}</p>{text && <p className="max-w-md text-muted-foreground">{text}</p>}{children}</div>
export const Failed = ({ error, retry }: { error: unknown; retry?: () => void }) =>
  <div role="alert" className="grid justify-items-center gap-3 px-4 py-10 text-center"><AlertCircle className="size-7 text-destructive" aria-hidden /><p className="max-w-md font-semibold">{error instanceof ApiError ? error.message : 'This could not be loaded.'}</p>{retry && <Button onClick={retry}>Try again</Button>}</div>

/** Loading, error and empty states for any query, in one place. */
export function Query<T>({ q, children, rows, empty }: { q: { data?: T; isPending: boolean; error: unknown; refetch: () => unknown }; children: (d: T) => ReactNode; rows?: number; empty?: (d: T) => ReactNode }) {
  if (q.data !== undefined) return <>{(empty && empty(q.data)) || children(q.data)}</>
  return q.isPending ? <Loading rows={rows} /> : <Failed error={q.error} retry={() => q.refetch()} />
}
