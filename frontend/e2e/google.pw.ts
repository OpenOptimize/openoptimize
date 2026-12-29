import type { GoogleConnection } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

const live = (by = 'Sam Owner'): GoogleConnection => ({ connected: '2026-12-20T02:00:00Z', connected_by: by, problem: '', checked: null, revision: 'r1' })

// Connecting Google to read Search Console, in Settings → Integrations (decision 0070).

test('with no keys, the option is hidden and the redirect address and guide are shown', async ({ page, api }) => {
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await expect(section.getByText('This install has no Google keys yet')).toBeVisible()
  await expect(section.getByText('/api/google/callback')).toBeVisible()
  await expect(section.getByRole('link', { name: 'How to add them' })).toHaveAttribute('href', /search-console/)
  await expect(section.getByRole('button')).toHaveCount(0)
  expect(api.writes).toEqual([])
})

test('connecting goes to Google for the level chosen, and coming back says how it went once', async ({ page, api }) => {
  api.google.configured = true
  let asked = ''
  await page.route('https://accounts.google.com/**', (route) => {
    asked = route.request().url()
    return route.fulfill({ contentType: 'text/html', body: 'Google' })
  })
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await section.getByRole('button', { name: 'Connect Google' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('radio', { name: 'Every workspace in Test organisation' })).toBeChecked()
  await dialog.getByRole('radio', { name: 'This workspace only' }).check()
  await dialog.getByRole('button', { name: 'Continue to Google' }).click()
  await page.waitForURL('https://accounts.google.com/**')
  expect(asked).toContain('test_level=workspace')

  api.google.workspace = live()
  await page.goto('/settings/integrations?google=connected')
  await expect(section.getByText('Google is connected.')).toBeVisible()
  await expect(section.getByText('Connected by Sam Owner on 20 Dec 2026')).toBeVisible()
  await expect(page).toHaveURL(/\/settings\/integrations$/)
  await page.reload()
  await expect(section.getByText('This workspace only')).toBeVisible()
  await expect(section.getByText('Google is connected.')).toHaveCount(0)

  // Only the level still free is offered.
  await section.getByRole('button', { name: 'Connect Google' }).click()
  await expect(dialog.getByRole('radio')).toHaveCount(1)
})

test('connecting names the connection that stood when the dialog opened', async ({ page, api }) => {
  api.google.configured = true
  api.google.organisation = live()
  // The check that runs on opening the page brings in a connection made by someone else.
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  await page.route('**/api/google/check', async (route) => {
    await held
    await route.fulfill({ json: { ...api.google, workspace: live('Ash Admin') } })
  })
  // The page may get as far as Google before the test ends.
  await page.route('https://accounts.google.com/**', (route) => route.fulfill({ contentType: 'text/html', body: 'Google' }))
  await page.goto('/settings/integrations')
  await page.getByRole('button', { name: 'Connect Google' }).click()
  answer()
  await expect(page.getByText('Connected by Ash Admin on 20 Dec 2026')).toBeVisible()
  await page.route('https://accounts.google.com/**', (route) => route.fulfill({ contentType: 'text/html', body: 'Google' }))
  const sent = page.waitForRequest('**/api/google/connect')
  await page.getByRole('dialog').getByRole('button', { name: 'Continue to Google' }).click()
  expect((await sent).postDataJSON()).toEqual({ level: 'workspace', revision: '' })
  await page.waitForURL('https://accounts.google.com/**')
})

test('coming back from Google with the Back button leaves the dialog usable', async ({ page, api }) => {
  api.google.configured = true
  // Never answered, as the page is left while the button says it is opening Google.
  await page.route('**/api/google/connect', () => {})
  await page.goto('/settings/integrations')
  await page.getByRole('button', { name: 'Connect Google' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Continue to Google' }).click()
  await expect(dialog.getByRole('button', { name: 'Opening Google…' })).toBeDisabled()
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })))
  await expect(dialog.getByRole('button', { name: 'Continue to Google' })).toBeEnabled()
})

test('a made-up outcome says nothing', async ({ page }) => {
  await page.goto('/settings/integrations?google=%3Cb%3Ehello')
  await expect(page).toHaveURL(/\/settings\/integrations$/)
  await expect(page.getByRole('region', { name: 'Google Search Console' }).getByRole('alert')).toHaveCount(0)
})

test('a withdrawn connection offers Reconnect, and disconnecting says when Google was not told', async ({ page, api }) => {
  api.google.configured = true
  api.google.organisation = live()
  api.googleCheck = 'reconnect'
  api.googleRevoked = false
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await expect(section.getByText('Google no longer accepts this connection.')).toBeVisible()
  await expect(section.getByRole('button', { name: 'Reconnect: Every workspace in Test organisation' })).toBeVisible()
  await section.getByRole('button', { name: 'Disconnect: Every workspace in Test organisation' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Figures already imported are kept.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Disconnect', exact: true }).click()
  await expect(section.getByText('Google couldn’t be told')).toBeVisible()
  await expect(section.getByRole('link', { name: 'Open your Google account' })).toBeVisible()
  await expect(section.getByText('No Google account is connected yet.')).toBeVisible()
})

test('a check answered after a disconnect does not bring the connection back', async ({ page, api }) => {
  api.google.configured = true
  api.google.workspace = live()
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  const before = JSON.stringify(api.google)
  await page.route('**/api/google/check', async (route) => {
    await held
    await route.fulfill({ contentType: 'application/json', body: before })
  })
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await section.getByRole('button', { name: 'Disconnect: This workspace only' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Disconnect', exact: true }).click()
  await expect(section.getByText('Google is disconnected.')).toBeVisible()
  const late = page.waitForResponse('**/api/google/check')
  answer()
  await (await late).finished()
  await expect(section.getByText('No Google account is connected yet.')).toBeVisible()
  await expect(section.getByText('Connected by')).toHaveCount(0)
})

for (const width of [390, 1440]) {
  test(`nothing runs off the side at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 844 })
    api.google = {
      ...api.google, configured: true, organisation_name: 'NorthernRiversPlumbingAndGutterCleaningServicesGroup',
      organisation: live('a-very-long-address-with-no-spaces@northernriversplumbing.example.com'), workspace: live(),
    }
    api.googleCheck = 'reconnect'
    api.workspaceProperties.properties = [
      { level: 'workspace', site_url: 'https://www.northernriversplumbingandguttercleaningservicesgroup.example.com/au/', readable: true, sites: [] },
      { level: 'workspace', site_url: 'sc-domain:example.com', readable: true, sites: [{ id: 's1', name: 'NorthernRiversPlumbingAndGutterCleaningServicesGroup' }] },
    ]
    await page.goto('/settings/integrations')
    await expect(page.getByRole('button', { name: 'Reconnect: This workspace only' })).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('properties show the sites that use them, and one nobody uses opens the form filled in', async ({ page, api }) => {
  api.google.configured = true
  api.google.workspace = live()
  api.workspaceProperties.properties = [
    { level: 'workspace', site_url: 'sc-domain:example.com', readable: true, sites: [{ id: 's1', name: 'Example AU' }, { id: 's2', name: 'Example NZ' }] },
    { level: 'workspace', site_url: 'https://shop.example.com/au/', readable: true, sites: [] },
  ]
  await page.goto('/settings/integrations')
  await expect(page.getByRole('row', { name: 'example.com Example AU, Example NZ' })).toBeVisible()
  await expect(page.getByRole('link', { name: /^Create site from/ })).toHaveCount(1)
  await page.getByRole('link', { name: 'Create site from https://shop.example.com/au/' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add a site' })
  await expect(dialog.getByLabel('Home page')).toHaveValue('https://shop.example.com/au/')
  await expect(dialog.getByLabel('Covers')).toHaveValue('shop.example.com/au/')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page).toHaveURL(/\/settings\/sites$/)
})

test('when Google can’t be reached the rest of Integrations still works', async ({ page, api }) => {
  api.google.configured = true
  api.google.workspace = live()
  api.workspaceProperties = {
    properties: [{ level: 'workspace', site_url: 'sc-domain:example.com', readable: false, sites: [{ id: 's1', name: 'Example AU' }] }],
    problems: { workspace: 'unreachable' },
  }
  await page.goto('/settings/integrations')
  await expect(page.getByRole('alert')).toContainText('Google didn’t answer')
  await expect(page.getByRole('row', { name: 'example.com Example AU' })).toBeVisible()
  await expect(page.getByText('No WordPress site is connected yet.').or(page.getByText('Add the website under'))).toBeVisible()
  api.workspaceProperties.problems = {}
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('the old Publishing address goes to Integrations and keeps what it says', async ({ page }) => {
  await page.goto('/settings/publishing?problem=cancelled')
  await expect(page).toHaveURL(/\/settings\/integrations$/)
  await expect(page.getByRole('alert')).toContainText("wasn't approved in WordPress")
})
