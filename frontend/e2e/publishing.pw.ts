import { connection } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Settings → Integrations: connecting, seeing and removing a WordPress site (#262).

const site = { id: 's1', name: 'Example AU', home: 'https://example.com/', scopes: [], markets: [{ country: 'AU', language: 'en', is_primary: true }], is_default: true }

const port = process.env.E2E_PORT ?? 5181

// The install guide opens it at localhost, which WordPress won't send a password back to. The
// other wording is for any other http address, shown here at the one the tests can reach.
for (const [host, said] of [
  ['localhost', `open OpenOptimize at http://127.0.0.1:${port} and sign in to OpenOptimize there`],
  ['127.0.0.1', 'needs OpenOptimize to be open over https or at 127.0.0.1'],
]) {
  test.describe(`at http://${host} where the approval screen can't be used`, () => {
    test.use({ baseURL: `http://${host}:${port}`, viewport: { width: 390, height: 844 } })

    test('the dialog says why and what to do', async ({ page, api }) => {
      api.sites = [site as unknown as (typeof api.sites)[number]]
      api.approves = false
      api.approvalNeedsHttps = true
      await page.goto('/settings/integrations')
      await page.getByRole('button', { name: 'Connect a site' }).click()
      await page.getByLabel('WordPress address').fill('example.com')
      await page.getByRole('button', { name: 'Continue' }).click()
      await expect(page.getByRole('dialog')).toContainText(said)
      await expect(page.getByLabel('Application password')).toBeVisible()
      await expectNoPageOverflow(page)
    })

    test('and says it when reconnecting', async ({ page, api }) => {
      api.connections = [connection({ stopped: 'unreadable' })]
      api.approves = false
      api.approvalNeedsHttps = true
      await page.goto('/settings/integrations')
      await page.getByRole('button', { name: /^Reconnect / }).click()
      await page.getByRole('button', { name: 'Continue' }).click()
      await expect(page.getByRole('dialog')).toContainText(said)
    })
  })
}

test('each site to connect to shows its icon, or letters', async ({ page, api }) => {
  await page.setViewportSize({ width: 375, height: 700 })
  const other = { ...site, id: 's2', name: 'A second site with a name far too long for a phone to show on one line', home: 'https://www.other.example/', is_default: false }
  api.sites = [site, other] as unknown as typeof api.sites
  api.icons = ['example.com']
  await page.goto('/settings/publishing')
  await page.getByRole('button', { name: 'Connect a site' }).click()
  const pick = page.getByRole('combobox', { name: 'Site' })
  await expect(pick).toContainText('Example AU')
  await expect(pick.locator('img')).toBeVisible()
  await pick.click()
  await expect(page.getByRole('option', { name: 'Example AU' }).locator('img')).toBeVisible()
  const long = page.getByRole('option', { name: other.name })
  // Cut short with an ellipsis inside its row, not by the edge of the list.
  const [name, row] = [await long.getByText(other.name).boundingBox(), await long.boundingBox()]
  expect(name!.x + name!.width).toBeLessThanOrEqual(row!.x + row!.width)
  await long.click()
  await expect(pick).toContainText('OT')
  await expect(pick).toContainText(other.name)
  await expectNoPageOverflow(page)
  await page.getByLabel('WordPress address').fill('example.com')
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect.poll(() => api.publishing.at(-1)?.body).toMatchObject({ site: 's2' })
})

for (const width of [390, 1366]) {
  test.describe(`at ${width} px`, () => {
    test.beforeEach(async ({ page, api }) => {
      await page.setViewportSize({ width, height: 844 })
      api.sites = [site as unknown as (typeof api.sites)[number]]
    })

    test('a site is connected by pasting a password, then edited and disconnected', async ({ page, api }) => {
      api.approves = false
      await page.goto('/settings/integrations')
      await expect(page.getByText('No WordPress site is connected yet.')).toBeVisible()
      await page.getByRole('button', { name: 'Connect a site' }).click()
      const dialog = page.getByRole('dialog')

      await dialog.getByLabel('WordPress address').fill('http://old.example.com')
      await dialog.getByRole('button', { name: 'Continue' }).click()
      await expect(dialog.getByRole('alert')).toContainText("doesn't use https")
      await dialog.getByLabel('WordPress address').fill('example.com')
      await dialog.getByRole('button', { name: 'Continue' }).click()
      await expect(dialog.getByText('Found Northern Rivers Plumbing at example.com.')).toBeVisible()
      // No approval screen at all is nothing this install can change, so nothing is said of it.
      await expect(dialog).not.toContainText('127.0.0.1')
      await dialog.getByLabel('WordPress user name').fill('sam-editor')
      await dialog.getByLabel('Application password').fill('abcd efgh')
      await expectNoPageOverflow(page)
      await dialog.getByRole('button', { name: 'Connect', exact: true }).click()

      await expect(page.getByText('sam-editor (Editor)')).toBeVisible()
      await expect(page.getByText('Yoast SEO')).toBeVisible()
      expect(api.publishing.at(-1)?.body).toEqual({ state: 'a-state', login: 'sam-editor', password: 'abcd efgh' })

      await page.getByRole('button', { name: 'Edit Live site' }).click()
      await dialog.getByLabel('SEO plugin').selectOption('rank_math')
      await dialog.getByLabel('Who can publish live').selectOption('Owners and admins only')
      await dialog.getByLabel('API tokens can publish live').check()
      await expectNoPageOverflow(page)
      await dialog.getByRole('button', { name: 'Save' }).click()
      await expect(page.getByText('Rank Math (set by hand)')).toBeVisible()
      await expect(page.getByText('Owners and admins only, and API tokens')).toBeVisible()
      expect(api.publishing.at(-1)?.body).toMatchObject({ who_publishes_live: 'admins', tokens_publish_live: true, description_as_excerpt: false })

      await page.getByRole('button', { name: 'Disconnect Live site' }).click()
      await expect(dialog).toContainText('Nothing changes in WordPress')
      await dialog.getByRole('button', { name: 'Disconnect' }).click()
      await expect(page.getByText('No WordPress site is connected yet.')).toBeVisible()
      await expectNoPageOverflow(page)
    })

    test('WordPress approves it, and the address is clean afterwards', async ({ page }) => {
      await page.goto('/settings/integrations')
      await page.getByRole('button', { name: 'Connect a site' }).click()
      await page.getByLabel('WordPress address').fill('example.com')
      await page.getByRole('button', { name: 'Continue' }).click()
      await page.getByRole('link', { name: 'Approve in WordPress' }).click()
      await expect(page.getByText('Connected.')).toBeVisible()
      await expect(page).toHaveURL(/\/settings\/integrations$/)
    })

    test('what went wrong is said once', async ({ page }) => {
      await page.goto('/settings/integrations?problem=cancelled')
      await expect(page.getByRole('alert')).toContainText("wasn't approved in WordPress")
      await expect(page).toHaveURL(/\/settings\/integrations$/)
      await page.reload()
      await expect(page.getByText('No WordPress site is connected yet.')).toBeVisible()
      await expect(page.getByRole('alert')).toHaveCount(0)
    })

    test('a role that cannot connect sites is told, not left on an error', async ({ page, api }) => {
      api.role = 'member'
      await page.goto('/settings/integrations?problem=workspace')
      await expect(page.getByRole('alert')).toContainText("your role in this workspace can't connect WordPress sites")
    })

    test('a password that cannot be read is explained', async ({ page, api }) => {
      api.connections = [connection({ stopped: 'unreadable' })]
      await page.goto('/settings/integrations')
      await expect(page.getByText('Needs reconnecting')).toBeVisible()
      await expect(page.getByText('Its link key has changed')).toBeVisible()
    })

    test('an administrator and a connection that stopped are pointed out', async ({ page, api }) => {
      api.connections = [
        connection({ role: 'administrator', is_admin: true, login: 'admin' }),
        connection({ id: 'c2', name: 'Staging', address: 'https://staging.a-very-long-subdomain-for-a-plumbing-business.example.com/wordpress', stopped: 'access' }),
      ]
      await page.goto('/settings/integrations')
      await expect(page.getByText('Reconnect as an Editor to be safer.')).toBeVisible()
      await expect(page.getByText('Needs reconnecting')).toBeVisible()
      await expectNoPageOverflow(page)
      await page.getByRole('button', { name: 'Reconnect Staging' }).click()
      await page.getByRole('button', { name: 'Continue' }).click()
      await expect(page.getByText('revoke the old OpenOptimize password')).toBeVisible()
      expect(api.publishing.at(-1)?.body).toMatchObject({ connection: 'c2', address: 'https://staging.a-very-long-subdomain-for-a-plumbing-business.example.com/wordpress' })
    })
  })
}

test('with no site there is a way to add one first', async ({ page, api }) => {
  api.sites = []
  await page.goto('/settings/integrations')
  await expect(page.getByRole('button', { name: 'Connect a site' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Sites' }).last()).toHaveAttribute('href', '/settings/sites')
})
