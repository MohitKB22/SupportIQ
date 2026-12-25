import { expect, type Page } from '@playwright/test'

export async function enter(page: Page, role: 'Customer' | 'Support agent' | 'Administrator') {
  await page.context().clearCookies()
  await page.goto('/')
  await page.getByRole('button', { name: new RegExp(`^${role}.*Open workspace`) }).click()
  await expect(page.getByRole('button', { name: /Account menu/ })).toBeVisible()
}
/** Calls the API from the page, the way a curious user could from the browser console. */
export const call = (page: Page, path: string, init: { method?: string; body?: unknown } = {}) => page.evaluate(async ([p, i]) => {
  const csrf = document.cookie.match(/siq_csrf=([^;]+)/)?.[1] ?? ''
  const r = await fetch(`/api/v1${p}`, { method: i.method ?? 'GET', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: i.body ? JSON.stringify(i.body) : undefined })
  return { status: r.status, body: await r.json().catch(() => null) }
}, [path, init] as const)
