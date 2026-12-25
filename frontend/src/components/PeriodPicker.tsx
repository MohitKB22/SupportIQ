import { useState } from 'react'
import { Button, Dialog, Field, Input, Select } from '@/components/ui'
import { useFilters } from '@/hooks'
import { qs } from '@/lib/api'

export function usePeriod(fallback = '30d') {
  const f = useFilters()
  const period = f.get('period') || fallback, start = f.get('start'), end = f.get('end'), team = f.get('team')
  return { period, start, end, team, setTeam: (t: string) => f.set({ team: t }), setPeriod: (p: string, s = '', e = '') => f.set({ period: p, start: s, end: e }), query: qs({ period, start: period === 'custom' && start, end: period === 'custom' && end, team_id: team }) }
}
export function PeriodPicker({ p }: { p: ReturnType<typeof usePeriod> }) {
  const [open, setOpen] = useState(false), [s, setS] = useState(p.start), [e, setE] = useState(p.end)
  return <><Select aria-label="Period" className="w-auto" value={p.period} onChange={(x) => (x.target.value === 'custom' ? setOpen(true) : p.setPeriod(x.target.value))}>
    <option value="today">Today</option><option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="90d">Last 90 days</option><option value="custom">{p.period === 'custom' ? `${p.start} to ${p.end}` : 'Custom dates'}</option></Select>
    {p.period === 'custom' && <Button onClick={() => setOpen(true)}>Change dates</Button>}
    <Dialog open={open} onClose={() => setOpen(false)} title="Custom dates"><form className="grid gap-4" onSubmit={(x) => { x.preventDefault(); p.setPeriod('custom', s, e); setOpen(false) }}><div className="grid gap-4 sm:grid-cols-2"><Field label="From">{(a) => <Input type="date" required max={e || undefined} value={s} onChange={(x) => setS(x.target.value)} {...a} />}</Field><Field label="To">{(a) => <Input type="date" required min={s || undefined} value={e} onChange={(x) => setE(x.target.value)} {...a} />}</Field></div>
      <div className="flex justify-end gap-2"><Button onClick={() => setOpen(false)}>Cancel</Button><Button type="submit" variant="primary">Show these dates</Button></div></form></Dialog></>
}
