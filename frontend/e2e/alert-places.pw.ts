import type { Page } from '@playwright/test'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill } from './alerts-data.ts'

// Where a site's alerts go (decision 0214). Every address is made up, and nothing is sent.

test.beforeEach(({ api }) => fill(api))
const open = (page: Page) => page.goto('/sites/s1/alerts?tab=settings#where')
const form = (page: Page) => page.getByRole('dialog')

for (const width of [390, 768, 1440]) {
  test(`the list and the form fit at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await expect(page.getByRole('heading', { name: 'sam@example.com' })).toBeVisible()
    await expect(page.getByText('Daily at 8:00 am, New York time')).toBeVisible()
    await expect(page.getByText('Slack refused it (404)')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Add', exact: true }).click()
    await form(page).getByLabel('How often').selectOption('weekly')
    await expectNoPageOverflow(page)
    expect(await form(page).evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  })
}

test('a Slack address is sent once, and what is refused is said', async ({ page, api }) => {
  await open(page)
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await form(page).getByRole('button', { name: 'Slack' }).click()
  await form(page).getByLabel('Channel name').fill('#growth')
  const address = form(page).getByLabel('Incoming webhook address')
  await expect(address).toHaveAttribute('type', 'password')
  await address.fill('https://example.com/x')
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(form(page).getByText('That isn\'t a Slack address')).toBeVisible()
  await address.fill('https://hooks.slack.com/services/T0/B0/made-up')
  await form(page).getByLabel('How often').selectOption('now')
  await form(page).getByRole('checkbox', { name: 'Good news' }).uncheck()
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(form(page)).toHaveCount(0)
  await expect(page.getByRole('heading', { name: '#growth' })).toBeVisible()
  expect(api.placesSent.at(-1)).toMatchObject({ kind: 'slack', address: 'https://hooks.slack.com/services/T0/B0/made-up', levels: ['look', 'watch'], when: 'now', person: null, webhook: null, all_sites: false })
})

test('one is changed without its address, turned off, and deleted once sure', async ({ page, api }) => {
  await open(page)
  await page.getByRole('button', { name: 'Edit #seo' }).click()
  await form(page).getByLabel('How often').selectOption('daily')
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(form(page)).toHaveCount(0)
  expect(api.placesSent.at(-1)).toMatchObject({ address: '', when: 'daily', name: '#seo', all_sites: true })
  await page.getByRole('switch', { name: 'Send alerts to #seo' }).click()
  await expect(page.getByRole('switch', { name: 'Send alerts to #seo' })).not.toBeChecked()
  await page.getByRole('button', { name: 'Edit #seo' }).click()
  await form(page).getByRole('button', { name: 'Delete' }).click()
  await form(page).getByRole('button', { name: 'Yes, delete it' }).click()
  await expect(page.getByRole('heading', { name: '#seo' })).toHaveCount(0)
})

test('a test says whether it went', async ({ page, api }) => {
  await open(page)
  await page.getByRole('button', { name: 'Send a test to sam@example.com' }).click()
  await expect(page.getByText('Test sent.')).toBeVisible()
  api.placeTested = 'The mail server didn’t take the message.'
  await page.getByRole('button', { name: 'Send a test to sam@example.com' }).click()
  await expect(page.getByText('The mail server didn’t take the message.')).toBeVisible()
  await expect(page.getByText('Test sent.')).toHaveCount(0)
})

test('a test stops at a sign-in redirect', async ({ page }) => {
  const signIn = '/sign-in-for-test'
  const requested: string[] = []
  page.on('request', (request) => requested.push(new URL(request.url()).pathname))
  await page.route('**/api/sites/s1/alerts/places/place-1/test', (route) =>
    route.fulfill({ status: 302, headers: { location: signIn } }),
  )
  await open(page)
  const button = page.getByRole('button', { name: 'Send a test to sam@example.com' })
  await button.click()
  await expect(page.getByText('Reload and sign in again to send a test.')).toBeVisible()
  await expect(button).toBeEnabled()
  expect(requested).not.toContain(signIn)
})

test('a test whose request stalls stops waiting', async ({ page }) => {
  await page.clock.install()
  await page.route('**/api/sites/s1/alerts/places/place-1/test', () => {})
  await open(page)
  const button = page.getByRole('button', { name: 'Send a test to sam@example.com' })
  await button.click()
  await expect(button).toBeDisabled()
  await page.clock.fastForward(20_000)
  await expect(page.getByText('The test took too long. Check the destination before trying again.')).toBeVisible()
  await expect(button).toBeEnabled()
})

test('without email or webhooks it says what to do', async ({ page, api }) => {
  api.alertPlaces = { places: [], people: api.alertPlaces.people, webhooks: [], mail: false }
  await open(page)
  await expect(page.getByText('Only here, until you add')).toBeVisible()
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await form(page).getByRole('button', { name: 'Email' }).click()
  await expect(form(page).getByText('Email isn’t set up on this server')).toBeVisible()
  await expect(form(page).getByRole('button', { name: 'Save' })).toBeDisabled()
  await form(page).getByRole('button', { name: 'Webhook' }).click()
  await expect(form(page).getByRole('link', { name: 'API and webhooks' })).toBeVisible()
  await expect(form(page).getByRole('button', { name: 'Save' })).toBeDisabled()
})

test('a weekly summary can come with alerts or alone', async ({ page, api }) => {
  await open(page)
  await expect(page.getByText('Weekly summary on Mondays')).toBeVisible()
  await page.getByRole('button', { name: 'Edit sam@example.com' }).click()
  await form(page).getByRole('checkbox', { name: 'Weekly summary' }).check()
  await form(page).getByLabel('Day').selectOption('Friday')
  await expect(form(page).getByLabel('Hour')).toHaveCount(1)
  for (const name of ['Needs a look', 'Watch', 'Good news']) await form(page).getByRole('checkbox', { name }).uncheck()
  await expect(form(page).getByLabel('How often')).toHaveCount(0)
  await form(page).getByLabel('Hour').selectOption('7:00 am')
  await form(page).getByRole('checkbox', { name: 'Weekly summary' }).uncheck()
  await expect(form(page).getByRole('button', { name: 'Save' })).toBeDisabled()
  await form(page).getByRole('checkbox', { name: 'Weekly summary' }).check()
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Weekly summary every Friday at 7:00 am, New York time')).toBeVisible()
  expect(api.placesSent.at(-1)).toMatchObject({ digest: true, levels: [], weekday: 4, hour: 7 })
})
