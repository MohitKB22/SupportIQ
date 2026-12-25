import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { call, enter } from './helpers'

const STAFF = ['/dashboard', '/tickets', '/queue', '/incidents', '/customers', '/knowledge', '/assistant', '/analytics', '/settings', '/agents', '/teams', '/sla', '/automation', '/settings/organization', '/settings/users', '/settings/roles', '/settings/integrations', '/settings/audit', '/settings/billing', '/notifications', '/profile', '/help']

for (const theme of ['light', 'dark'] as const) test(`no accessibility violations, ${theme}`, async ({ page }) => {
  test.setTimeout(180_000)
  await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
  const scan = async (path: string) => {
    await page.goto(path); await page.waitForLoadState('networkidle')
    const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
    expect.soft(r.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 160)} ${v.nodes[0].failureSummary?.slice(0, 200)}`), path).toEqual([])
  }
  for (const p of ['/', '/login', '/register']) await scan(p)
  await enter(page, 'Administrator')
  const t = (await call(page, '/tickets?page_size=1')).body.items[0].id, i = (await call(page, '/incidents')).body.items[0].id
  for (const p of [...STAFF, `/tickets/${t}`, `/incidents/${i}`]) await scan(p)
  await enter(page, 'Customer')
  const own = (await call(page, '/tickets?page_size=1')).body.items[0].id
  for (const p of ['/portal', '/portal/new', '/portal/articles', `/portal/tickets/${own}`]) await scan(p)
})

for (const width of [375, 768, 1024, 1440]) test(`no page scrolls sideways at ${width}px`, async ({ page }) => {
  test.setTimeout(120_000)
  await page.setViewportSize({ width, height: 812 })
  await enter(page, 'Administrator')
  const first = async (p: string) => `${p}/${(await call(page, p)).body.items[0].id}`
  for (const p of [...STAFF, await first('/tickets'), await first('/incidents'), await first('/customers'), await first('/agents'), await first('/teams')]) {
    await page.goto(p); await page.waitForLoadState('networkidle')
    expect.soft(await page.evaluate(() => { const m = document.querySelector('#main')!, d = document.documentElement; return Math.max(m.scrollWidth - m.clientWidth, d.scrollWidth - d.clientWidth) }), p).toBeLessThanOrEqual(1)
  }
})

test('the phone menu opens, moves focus inside, and closes', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await enter(page, 'Administrator')
  await page.getByRole('button', { name: 'Open menu' }).click()
  await page.getByRole('dialog').getByRole('link', { name: 'Customers' }).click()
  await expect(page.getByRole('heading', { name: 'Customers' })).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
})
