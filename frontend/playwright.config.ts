import { defineConfig } from '@playwright/test'

/** Needs a running API with seeded data and DEMO_LOGIN=true. See "Tests" in the README. */
export default defineConfig({
  testDir: './e2e', timeout: 45_000, workers: 1, retries: process.env.CI ? 1 : 0, reporter: process.env.CI ? 'github' : 'list',
  use: { baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:4173', trace: 'retain-on-failure', viewport: { width: 1440, height: 900 }, launchOptions: { executablePath: process.env.CHROME || undefined } },
  webServer: process.env.E2E_BASE_URL ? undefined : { command: 'npm run build && npm run preview -- --host 127.0.0.1', url: 'http://127.0.0.1:4173', reuseExistingServer: true },
})
