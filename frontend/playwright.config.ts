import { defineConfig, devices } from '@playwright/test'

// Browser tests: the real app in headless Chromium, with the API answered by e2e/mock-api.ts.
// They check what jsdom cannot: layout, clipping, scrolling and keyboard reach.
const port = Number(process.env.E2E_PORT ?? 5181)

export default defineConfig({
  testDir: 'e2e',
  testMatch: '**/*.pw.ts',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    // No API behind it: every /api request is answered in the browser by the test.
    command: `npx vite --port ${port} --strictPort --host 127.0.0.1`,
    url: `http://127.0.0.1:${port}`,
    // Never reuse: a server already on this port may be another checkout, with other code.
    reuseExistingServer: false,
    timeout: 60_000,
  },
})
