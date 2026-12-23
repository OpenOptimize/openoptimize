import { defineConfig, devices } from '@playwright/test'

// Browser tests: the real app in headless Chromium (focus mode in WebKit too), with the API answered by e2e/mock-api.ts.
// They check what jsdom cannot: layout, clipping, scrolling and keyboard reach.
const port = Number(process.env.E2E_PORT ?? 5181)

export default defineConfig({
  testDir: 'e2e',
  testMatch: '**/*.pw.ts',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // No retries: a test that passes only sometimes should fail, not pass on a second go.
  retries: 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // The score counts up when it changes; with motion off it is drawn at once, so it holds still to be measured.
    reducedMotion: 'reduce',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    // Safari's engine, for focus mode alone (#316). In CI, and on request here: it needs more
    // system libraries than Chromium, and a machine without them should still pass its checks.
    ...(process.env.CI || process.env.E2E_WEBKIT ? [{ name: 'webkit', testMatch: '**/focus-mode.pw.ts', use: { ...devices['Desktop Safari'] } }] : []),
  ],
  webServer: {
    // No API behind it: every /api request is answered in the browser by the test.
    command: `npx vite --port ${port} --strictPort --host 127.0.0.1`,
    // Point Vite's /api pass-through at a closed port, so even a request the tests miss cannot
    // reach a Django server running on this machine.
    env: { OPENOPTIMIZE_API: 'http://127.0.0.1:9' },
    url: `http://127.0.0.1:${port}`,
    // Never reuse: a server already on this port may be another checkout, with other code.
    reuseExistingServer: false,
    timeout: 60_000,
  },
})
