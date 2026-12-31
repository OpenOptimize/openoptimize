import type { GoogleAccount } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

const account = (over: Partial<GoogleAccount> = {}): GoogleAccount => ({
  id: 'g1', product: 'search_console', level: 'workspace', email: 'sam@agency.example', connected: '2026-12-20T02:00:00Z', connected_by: 'Sam Owner', problem: '', checked: null, revision: 'r1', ...over,
})
const jo = (over: Partial<GoogleAccount> = {}) => account({ id: 'g2', email: 'jo@client.example', level: 'organisation', connected_by: 'Jo Admin', revision: 'r2', ...over })

// Connecting Google to read Search Console, in Settings → Integrations (decisions 0070 and 0140).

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
  await section.getByRole('button', { name: 'Connect Search Console' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('radio', { name: 'Every workspace in Test organization' })).toBeChecked()
  await dialog.getByRole('radio', { name: 'This workspace only' }).check()
  const sent = page.waitForRequest('**/api/google/connect')
  await dialog.getByRole('button', { name: 'Continue to Google' }).click()
  expect((await sent).postDataJSON()).toEqual({ product: 'search_console', level: 'workspace' })
  await page.waitForURL('https://accounts.google.com/**')
  expect(asked).toContain('test_level=workspace')

  api.google.accounts = [account()]
  await page.goto('/settings/integrations?google=connected&product=search_console')
  await expect(section.getByText('The Google account is connected.')).toBeVisible()
  await expect(section.getByText('sam@agency.example')).toBeVisible()
  await expect(section.getByText('This workspace only · Connected by Sam Owner on 20 Dec 2026')).toBeVisible()
  await expect(page).toHaveURL(/\/settings\/integrations$/)
  await page.reload()
  await expect(section.getByText('sam@agency.example')).toBeVisible()
  await expect(section.getByText('The Google account is connected.')).toHaveCount(0)

  // Another can be added, for either level.
  await section.getByRole('button', { name: 'Add account' }).click()
  await expect(dialog.getByRole('radio')).toHaveCount(2)
})

test('reconnecting names the account and the connection that was shown', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account({ problem: 'reconnect' }), jo()]
  // The check that runs on opening the page brings in a connection made by someone else.
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  await page.route('**/api/google/check', async (route) => {
    await held
    await route.fulfill({ json: { ...api.google, accounts: [account({ connected_by: 'Ash Admin', revision: 'r9' }), jo()] } })
  })
  await page.route('https://accounts.google.com/**', (route) => route.fulfill({ contentType: 'text/html', body: 'Google' }))
  await page.goto('/settings/integrations')
  await page.getByRole('button', { name: 'Reconnect sam@agency.example' }).click()
  const dialog = page.getByRole('dialog', { name: 'Reconnect sam@agency.example' })
  await expect(dialog.getByRole('radio')).toHaveCount(0)
  answer()
  await expect(page.getByText(/Connected by Ash Admin/)).toBeVisible()
  const sent = page.waitForRequest('**/api/google/connect')
  await dialog.getByRole('button', { name: 'Continue to Google' }).click()
  expect((await sent).postDataJSON()).toEqual({ product: 'search_console', level: 'workspace', account: 'g1', revision: 'r1' })
  await page.waitForURL('https://accounts.google.com/**')
})

test('choosing another account while reconnecting says it was added', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account(), jo()]
  await page.goto('/settings/integrations?google=another&product=search_console')
  await expect(page.getByText('The account you chose is connected. The one you were reconnecting hasn’t changed')).toBeVisible()
})

test('coming back from Google with the Back button leaves the dialog usable', async ({ page, api }) => {
  api.google.configured = true
  // Never answered, as the page is left while the button says it is opening Google.
  await page.route('**/api/google/connect', () => {})
  await page.goto('/settings/integrations')
  await page.getByRole('button', { name: 'Connect Search Console' }).click()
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

test('a withdrawn account offers Reconnect, and removing it says when Google was not told', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account({ email: '' })]
  api.googleCheck = 'reconnect'
  api.googleEnded = 'untold'
  api.googleAfter.properties = [{ name: 'example.com', taken_by: null, sure: true }]
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await expect(section.getByText('Google no longer accepts this account. Reconnect it to get new figures.')).toBeVisible()
  await expect(section.getByRole('button', { name: 'Reconnect Google account' })).toBeVisible()
  await section.getByRole('button', { name: 'Remove Google account' }).click()
  const dialog = page.getByRole('dialog', { name: 'Remove Google account?' })
  await expect(dialog.getByText('No other account can see example.com, so new figures stop. History is kept.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Remove', exact: true }).click()
  await expect(section.getByText('Google couldn’t be told')).toBeVisible()
  await expect(section.getByRole('link', { name: 'Open your Google account' })).toBeVisible()
  await expect(section.getByText('No Google account is connected yet.')).toBeVisible()
})

test('disconnecting says first who takes over each property', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [jo(), account()]
  api.googleEnded = 'shared'
  api.googleAfter = {
    stays: true,
    properties: [
      { name: 'example.com', taken_by: 'sam@agency.example', sure: true },
      { name: 'https://shop.example.com/', taken_by: 'sam@agency.example', sure: true },
      { name: 'example.org', taken_by: 'sam@agency.example', sure: false },
      { name: 'example.net', taken_by: null, sure: true },
    ],
  }
  await page.goto('/settings/integrations')
  await page.getByRole('button', { name: 'Disconnect jo@client.example' }).click()
  const dialog = page.getByRole('dialog', { name: 'Disconnect jo@client.example?' })
  await expect(dialog.getByText('sam@agency.example will take over example.com and https://shop.example.com/.')).toBeVisible()
  await expect(dialog.getByText('sam@agency.example may take over example.org, but Google couldn’t be asked just now.')).toBeVisible()
  await expect(dialog.getByText('No other account can see example.net, so new figures stop. History is kept.')).toBeVisible()
  await expect(dialog.getByText('Other workspaces in Test organization lose this account too.')).toBeVisible()
  await expect(dialog.getByText('so its access at Google stays.')).toBeVisible()
  const sent = page.waitForRequest('**/api/google/disconnect')
  await dialog.getByRole('button', { name: 'Disconnect', exact: true }).click()
  expect((await sent).postDataJSON()).toEqual({ account: 'g2', revision: 'r2' })
  await expect(page.getByText('jo@client.example is disconnected. OpenOptimize may still have access at Google')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Open your Google account' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Disconnect sam@agency.example' })).toBeVisible()
})

test('a working account from before addresses were asked for can be reconnected to show its own', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account({ email: '' }), jo({ email: '', level: 'organisation' })]
  await page.goto('/settings/integrations')
  await expect(page.getByText('Reconnect it to show its address.')).toHaveCount(2)
  // Two with no address are told apart by who can use them.
  await expect(page.getByRole('button', { name: 'Disconnect Google account, Every workspace in Test organization, connected 20 Dec 2026' })).toBeVisible()
  await page.getByRole('button', { name: /^Reconnect Google account, This workspace only/ }).click()
  await expect(page.getByRole('dialog', { name: 'Reconnect Google account' })).toBeVisible()
})

test('a slow or failed check never holds up a disconnect, and no list from before it stays', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account(), jo()]
  api.workspaceProperties.properties = [{ site_url: 'sc-domain:example.com', readable: true, sites: [] }]
  await page.route('**/api/google/accounts/*/after', () => {})
  await page.goto('/settings/integrations')
  await expect(page.getByRole('row', { name: /example\.com/ })).toBeVisible()
  await page.route('**/api/search-console/properties', (route) => route.fulfill({ status: 503, json: { detail: 'Try again soon.' } }))
  await page.getByRole('button', { name: 'Disconnect sam@agency.example' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Disconnect', exact: true }).click()
  await expect(page.getByText('sam@agency.example is disconnected.')).toBeVisible()
  await expect(page.getByText('Try again soon.')).toBeVisible()
  await expect(page.getByRole('row', { name: /example\.com/ })).toHaveCount(0)
})

test('when an account stops working it says whether the others cover it', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account({ problem: 'reconnect' }), jo()]
  await page.route('**/api/google/check', (route) => route.fulfill({ json: api.google }))
  api.workspaceProperties = {
    properties: [{ site_url: 'sc-domain:example.com', readable: true, sites: [{ id: 's1', name: 'Example' }] }],
    problems: [{ email: 'sam@agency.example', problem: 'reconnect' }],
  }
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await expect(section.getByText('Your other accounts can read every property this workspace uses.')).toBeVisible()
  await expect(section.getByText('Not updating')).toHaveCount(0)
  await expect(section.getByRole('alert')).toHaveCount(0)
  api.workspaceProperties.properties[0].readable = false
  await page.reload()
  await expect(section.getByText('Reconnect it to get new figures.')).toBeVisible()
  await expect(section.getByRole('row', { name: /example\.com/ }).getByText('Not updating')).toBeVisible()
})

test('a check answered after a disconnect does not bring the connection back', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  const before = JSON.stringify(api.google)
  await page.route('**/api/google/check', async (route) => {
    await held
    await route.fulfill({ contentType: 'application/json', body: before })
  })
  await page.goto('/settings/integrations')
  const section = page.getByRole('region', { name: 'Google Search Console' })
  await section.getByRole('button', { name: 'Disconnect sam@agency.example' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Disconnect', exact: true }).click()
  await expect(section.getByText('sam@agency.example is disconnected.')).toBeVisible()
  const late = page.waitForResponse('**/api/google/check')
  answer()
  await (await late).finished()
  await expect(section.getByText('No Google account is connected yet.')).toBeVisible()
  await expect(section.getByText(/Connected by/)).toHaveCount(0)
})

for (const width of [390, 1440]) {
  test(`nothing runs off the side at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 844 })
    api.google = {
      ...api.google, configured: true, organisation_name: 'NorthernRiversPlumbingAndGutterCleaningServicesGroup',
      accounts: [jo({ email: 'a-very-long-address-with-no-spaces@northernriversplumbingandguttercleaning.example.com' }), account()],
    }
    api.googleCheck = 'reconnect'
    api.workspaceProperties.properties = [
      { site_url: 'https://www.northernriversplumbingandguttercleaningservicesgroup.example.com/au/', readable: true, sites: [] },
      { site_url: 'sc-domain:example.com', readable: true, sites: [{ id: 's1', name: 'NorthernRiversPlumbingAndGutterCleaningServicesGroup' }] },
    ]
    await page.goto('/settings/integrations')
    await expect(page.getByRole('button', { name: 'Reconnect sam@agency.example' })).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('properties show the sites that use them, and one nobody uses opens the form filled in', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.workspaceProperties.properties = [
    { site_url: 'sc-domain:example.com', readable: true, sites: [{ id: 's1', name: 'Example AU' }, { id: 's2', name: 'Example NZ' }] },
    { site_url: 'https://shop.example.com/au/', readable: true, sites: [] },
  ]
  await page.goto('/settings/integrations')
  await expect(page.getByRole('row', { name: 'example.com Example AU, Example NZ' })).toBeVisible()
  await expect(page.getByRole('link', { name: /^Create site from/ })).toHaveCount(1)
  await page.getByRole('link', { name: 'Create site from https://shop.example.com/au/' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add a site' })
  await expect(dialog.getByRole('radio', { name: 'https://shop.example.com/au/' })).toBeChecked()
  await expect(dialog.getByLabel('Name')).toHaveValue('Example')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page).toHaveURL(/\/settings\/sites$/)
})

test('when Google can’t be reached the rest of Integrations still works', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.workspaceProperties = {
    properties: [{ site_url: 'sc-domain:example.com', readable: false, sites: [{ id: 's1', name: 'Example AU' }] }],
    problems: [{ email: 'sam@agency.example', problem: 'unreachable' }],
  }
  await page.goto('/settings/integrations')
  await expect(page.getByRole('alert')).toContainText('Google didn’t answer')
  await expect(page.getByRole('row', { name: 'example.com Example AU' })).toBeVisible()
  await expect(page.getByText('No WordPress site is connected yet.').or(page.getByText('Add the website under'))).toBeVisible()
  api.workspaceProperties.problems = []
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('the old Publishing address goes to Integrations and keeps what it says', async ({ page }) => {
  await page.goto('/settings/publishing?problem=cancelled')
  await expect(page).toHaveURL(/\/settings\/integrations$/)
  await expect(page.getByRole('alert')).toContainText("wasn't approved in WordPress")
})
