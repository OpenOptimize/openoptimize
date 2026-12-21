import { defineConfig, devices } from '@playwright/test'

// Browser tests against the real backend (issue #304): Django on a fresh database of its own,
// seeded by scripts/e2e-backend.sh, with Vite passing /api through to it. The mocked-API tests
// in playwright.config.ts check layout; these check that what the form saves is what the
// backend keeps.
const port = Number(process.env.E2E_BACKEND_PORT ?? 5183)
const apiPort = Number(process.env.E2E_BACKEND_API_PORT ?? 8183)
const origin = `http://127.0.0.1:${port}`

export default defineConfig({
  testDir: 'e2e/backend',
  testMatch: '**/*.backend.ts',
  // One database for the run, so the tests take turns.
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never', outputFolder: 'playwright-report-backend' }]] : 'list',
  outputDir: 'test-results-backend',
  use: { baseURL: origin, trace: 'retain-on-failure', screenshot: 'only-on-failure', reducedMotion: 'reduce' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: 'bash ../scripts/e2e-backend.sh',
      env: { E2E_API_PORT: String(apiPort), E2E_ORIGIN: origin },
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
