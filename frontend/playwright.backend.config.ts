import { createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

// Browser tests against the real backend (issue #304): Django on a fresh database of its own,
// seeded by scripts/e2e-backend.sh, with Vite passing /api through to it. The mocked-API tests
// in playwright.config.ts check layout; these check that what the form saves is what the
// backend keeps.
// Each checkout gets its own ports and database, so two checkouts can run their checks at once.
const checkout = createHash('sha256').update(fileURLToPath(new URL('..', import.meta.url))).digest()
const offset = checkout.readUInt16BE(0) % 500
// High ports, clear of Postgres, Vite's and Django's usual ones and the mocked tests' 5181.
const port = Number(process.env.E2E_BACKEND_PORT ?? 15200 + offset)
const apiPort = Number(process.env.E2E_BACKEND_API_PORT ?? 18200 + offset)
const origin = `http://127.0.0.1:${port}`
const name = `e2e_${checkout.toString('hex').slice(0, 8)}`

export default defineConfig({
  testDir: 'e2e/backend',
  testMatch: '**/*.backend.ts',
  // One database for the run, so the tests take turns.
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never', outputFolder: 'playwright-report-backend' }]] : 'list',
  outputDir: 'test-results-backend',
  // No traces: one would hold the run's password as typed, and CI keeps failed runs' output.
  use: { baseURL: origin, trace: 'off', screenshot: 'only-on-failure', reducedMotion: 'reduce' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: 'bash ../scripts/e2e-backend.sh',
      env: { E2E_API_PORT: String(apiPort), E2E_ORIGIN: origin, E2E_NAME: name },
      // Answers 401 until someone signs in, which Playwright counts as up.
      url: `http://127.0.0.1:${apiPort}/api/sites`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx vite --port ${port} --strictPort --host 127.0.0.1`,
      env: { OPENOPTIMIZE_API: `http://127.0.0.1:${apiPort}` },
      url: origin,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})
