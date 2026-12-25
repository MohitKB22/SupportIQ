import { expect, test } from '@playwright/test'
import { call, enter } from './helpers'

const stamp = Date.now()

test('a ticket goes from customer to agent and back', async ({ page }) => {
  const subject = `Projector stays dark ${stamp}`
  await enter(page, 'Customer')
  await page.getByRole('link', { name: 'New ticket' }).first().click()
  await page.getByLabel('What is the problem?').fill(subject)
  await page.getByLabel('Tell us more').fill('The projector in room 4 shows no picture since this morning.')
  await page.getByLabel('Files').setInputFiles({ name: 'photo.txt', mimeType: 'text/plain', buffer: Buffer.from('error code 42') })
  await page.getByRole('button', { name: 'Send ticket' }).click()
  await expect(page.getByRole('heading', { name: subject })).toBeVisible()
  await expect(page.getByText('photo.txt')).toBeVisible()
  const id = page.url().split('/').pop()!

  await enter(page, 'Administrator')
  await page.goto(`/tickets/${id}`)
  await page.getByRole('button', { name: 'Take ticket' }).click()
  await expect(page.getByRole('combobox', { name: 'Agent' })).toHaveValue(/.+/)
  await page.getByRole('tab', { name: 'Internal note' }).click()
  await page.getByRole('textbox', { name: 'Internal note' }).fill('Lamp is probably dead, do not promise a date')
  await page.getByRole('button', { name: 'Add internal note' }).click()
  await expect(page.getByText('do not promise a date')).toBeVisible()
  await page.getByRole('tab', { name: 'Reply to customer' }).click()
  await page.getByRole('textbox', { name: 'Reply' }).fill('We replaced the lamp. Please try again.')
  await page.getByRole('button', { name: 'Send reply' }).click()
  await expect(page.getByLabel('Conversation').getByText('We replaced the lamp.')).toBeVisible()
  await page.getByRole('button', { name: 'Resolve' }).click()
  await page.getByRole('dialog').getByRole('textbox').first().fill('Replaced the projector lamp.')
  await page.getByRole('dialog').getByRole('button', { name: /Resolve/ }).click()
  await expect(page.getByRole('button', { name: 'Close ticket' })).toBeVisible()

  await enter(page, 'Customer')
  await page.goto(`/portal/tickets/${id}`)
  await expect(page.getByText('We replaced the lamp.')).toBeVisible()
  await expect(page.getByText('do not promise a date')).toHaveCount(0)
  expect(JSON.stringify((await call(page, `/tickets/${id}/comments`)).body)).not.toContain('do not promise')
  await page.getByText('4 of 5, Good').click({ force: true })
  await page.getByRole('button', { name: 'Send feedback' }).click()
  await expect(page.getByText('You rated our support 4 of 5')).toBeVisible()
})

test('a live reply appears without reloading', async ({ browser }) => {
  const a = await (await browser.newContext()).newPage(), b = await (await browser.newContext()).newPage()
  await enter(a, 'Customer')
  const t = (await call(a, '/tickets', { method: 'POST', body: { subject: `Live update ${stamp}`, description: 'Checking the live connection.' } })).body
  await a.goto(`/portal/tickets/${t.id}`)
  await a.waitForTimeout(1500)
  await enter(b, 'Administrator')
  await call(b, `/tickets/${t.id}/comments`, { method: 'POST', body: { content: 'This arrived live', visibility: 'public' } })
  await expect(a.getByLabel('Conversation').getByText('This arrived live')).toBeVisible({ timeout: 8000 })
})

test('a new organization starts empty and cannot reach anyone else’s data', async ({ page }) => {
  await enter(page, 'Administrator')
  const other = (await call(page, '/tickets?page_size=1')).body.items[0].id
  await page.context().clearCookies()
  await page.goto('/register')
  await page.getByLabel('Your name').fill('Nina New')
  await page.getByLabel('Work email').fill(`nina-${stamp}@example.com`)
  await page.getByLabel('Organization name').fill(`Newco ${stamp}`)
  await page.getByLabel('Password').fill('Plenty-long-42')
  await page.getByRole('button', { name: 'Create organization' }).click()
  await expect(page.getByRole('heading', { name: /Good (morning|afternoon|evening), Nina/ })).toBeVisible()
  await page.goto(`/tickets/${other}`)
  await expect(page.getByRole('alert')).toBeVisible()
  expect((await call(page, `/tickets/${other}`)).status).toBe(404)
  await page.goto('/tickets')
  await expect(page.getByText('No tickets match')).toBeVisible()
  await page.getByRole('button', { name: /Account menu/ }).click()
  await page.getByRole('menuitem', { name: 'Sign out' }).click()
  await page.goto('/login')
  await page.getByLabel('Email').fill(`nina-${stamp}@example.com`)
  await page.getByLabel('Password').fill('Plenty-long-42')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: /, Nina/ })).toBeVisible()
})

test('roles limit what people see and what the server allows', async ({ page }) => {
  await enter(page, 'Support agent')
  await page.getByRole('link', { name: 'Settings' }).click()
  await expect(page.getByRole('link', { name: /Teams/ })).toBeVisible()
  await expect(page.getByRole('link', { name: /Audit Logs/ })).toHaveCount(0)
  await page.goto('/settings/audit')
  await expect(page.getByText('Your role does not include this page')).toBeVisible()
  expect((await call(page, '/audit-logs')).status).toBe(403)
  await enter(page, 'Customer')
  for (const p of ['/customers', '/agents', '/analytics/dashboard', '/audit-logs']) expect((await call(page, p)).status, p).toBe(403)
})

test('the front page always offers the roles, also to a visitor who picked one before', async ({ page }) => {
  await enter(page, 'Customer')
  await expect(page).toHaveURL(/\/portal$/)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Welcome to SupportIQ' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Continue as Meera Kulkarni' })).toBeVisible()
  await page.getByRole('button', { name: /^Administrator/ }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await page.reload()
  await expect(page.getByRole('heading', { name: /, Priya/ })).toBeVisible()
  await page.getByRole('button', { name: /Account menu/ }).click()
  await page.getByRole('menuitem', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome to SupportIQ' })).toBeVisible()
})

test('switching role works from the account menu', async ({ page }) => {
  await enter(page, 'Customer')
  await page.getByRole('button', { name: /Account menu/ }).click()
  await page.getByRole('menuitem', { name: 'Support agent' }).click()
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible()
})

test('a new automation rule changes the next matching ticket', async ({ page }) => {
  await enter(page, 'Administrator')
  await page.goto('/automation')
  await page.getByRole('button', { name: 'New rule' }).click()
  const d = page.getByRole('dialog')
  await d.getByLabel('Name', { exact: true }).fill(`Tag scanners ${stamp}`)
  await d.getByRole('button', { name: 'Add condition' }).click()
  await d.getByLabel('Field').selectOption('subject'); await d.getByLabel('Comparison').selectOption('contains'); await d.getByLabel('Value').fill(`scanner${stamp}`)
  await d.getByLabel('Action').selectOption('add_tag'); await d.getByRole('textbox', { name: 'Tag' }).fill('scanner')
  await d.getByRole('button', { name: 'Save rule' }).click()
  await expect(page.getByRole('button', { name: `Edit Tag scanners ${stamp}` })).toBeVisible()
  const t = (await call(page, '/tickets', { method: 'POST', body: { subject: `Broken scanner${stamp}`, description: 'It does not scan.' } })).body
  await expect.poll(async () => (await call(page, `/tickets/${t.id}`)).body.tags, { timeout: 15_000 }).toContain('scanner')
  await page.getByRole('tab', { name: 'Execution history' }).click()
  await expect(page.getByRole('row', { name: new RegExp(`Tag scanners ${stamp}`) })).toBeVisible()
  await page.getByRole('tab', { name: 'Rules' }).click()
  await page.getByRole('button', { name: `Delete Tag scanners ${stamp}` }).click()
  await page.getByRole('button', { name: 'Delete rule' }).click()
  await expect(page.getByRole('button', { name: `Delete Tag scanners ${stamp}` })).toHaveCount(0)
})

test('the assistant answers with sources', async ({ page }) => {
  await enter(page, 'Support agent')
  await page.getByRole('link', { name: 'AI Assistant' }).click()
  await page.getByRole('button', { name: 'How do I fix a VPN that drops?' }).click()
  await expect(page.getByText('Sources')).toBeVisible()
  await page.getByRole('link', { name: 'Fix a VPN connection that drops' }).first().click()
  await expect(page.getByRole('heading', { name: 'Fix a VPN connection that drops' })).toBeVisible()
})

test('dashboard numbers match the lists behind them', async ({ page }) => {
  await enter(page, 'Administrator')
  for (const [tile, view] of [['Open tickets', 'open'], ['Unassigned', 'unassigned'], ['Missed SLA', 'breached']]) {
    await page.goto('/dashboard')
    const shown = (await page.getByLabel('Key numbers').getByRole('link', { name: tile }).textContent())!.replace(tile, '')
    expect((await call(page, `/tickets?view=${view}`)).body.total, tile).toBe(Number(shown))
  }
})
