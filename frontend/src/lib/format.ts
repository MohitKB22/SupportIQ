let zone: string | undefined
/** Times are shown in the organization's time zone, the same one the reports use. */
export const setZone = (tz?: string) => { zone = tz }

export const dateTime = (v?: string | null) => v ? new Date(v).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: zone }) : 'Not set'
export const date = (v?: string | null) => v ? new Date(v).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: zone }) : 'Not set'

export function ago(v: string) {
  const s = Math.max(0, (Date.now() - new Date(v).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`
  return date(v)
}
export function duration(seconds: number | null | undefined) {
  if (seconds === null || seconds === undefined) return 'No data'
  const m = Math.round(Math.abs(seconds) / 60)
  if (m < 60) return `${m} min`
  if (m < 2880) return `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`
  return `${Math.floor(m / 1440)} d${Math.floor((m % 1440) / 60) ? ` ${Math.floor((m % 1440) / 60)} h` : ''}`
}
export const size = (b: number) => (b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`)
export const human = (s: string) => { const t = s.replaceAll('_', ' '); return t.charAt(0).toUpperCase() + t.slice(1) }
export const num = (n: number | null | undefined, unit = '') => (n === null || n === undefined ? 'No data' : `${n.toLocaleString('en-GB')}${unit}`)
export const initials = (n: string) => n.split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase()
export const severity = (s: string) => s.replace('sev', 'SEV-')
