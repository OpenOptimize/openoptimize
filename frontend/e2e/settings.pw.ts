import type { Page } from '@playwright/test'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// One Settings screen with a section per address, How scores work for reading only, and a
// workspace's own split given as plain numbers, never as a "Custom weights" label (#274).

const WIDTHS = [
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1366, height: 768 },
] as const

const SECTIONS = [
  { slug: 'workspace', label: 'Workspace', heading: 'Workspace' },
  { slug: 'scoring', label: 'Scoring', heading: 'Scoring' },
  { slug: 'sites', label: 'Sites', heading: 'Sites' },
  { slug: 'people', label: 'People', heading: 'People' },
  { slug: 'integrations', label: 'Integrations', heading: 'Integrations' },
  { slug: 'api', label: 'API and webhooks', heading: 'API and webhooks' },
  { slug: 'usage', label: 'Usage and budget', heading: 'Usage and budget' },
] as const

const OLD = [
  { from: '/people', to: '/settings/people' },
  { from: '/automation', to: '/settings/api' },
  { from: '/usage', to: '/settings/usage' },
  { from: '/scoring', to: '/how-scores-work' },
] as const

/** The main menu's links, from the drawer on a phone or the side menu wider than that. */
async function menuLinks(page: Page, width: number): Promise<string[]> {
  if (width < 640) {
    await page.getByRole('button', { name: 'Menu', exact: true }).click()
    const drawer = page.getByRole('complementary', { name: 'Menu' })
    const names = await drawer.getByRole('link').allTextContents()
    await page.keyboard.press('Escape')
    return names
  }
  return page.locator('#menu').getByRole('link').allTextContents()
}

for (const size of WIDTHS) {
  const phone = size.width < 640
  test.describe(`at ${size.width} px`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize(size)
    })

    test('API and webhooks keeps each token\'s name and webhook\'s URL readable beside the section list', async ({ page, api }) => {
      api.automation = {
        base_url: 'https://openoptimize-northernriversplumbingandguttercleaningservices.example.com',
        tokens: [{ id: 't1', name: 'Publishing pipeline for the staging and production sites', prefix: 'oo_ab12', created: '2026-12-01T00:00:00Z', created_by: 'Sam', last_used: null, revoked: null }],
        webhooks: [{ id: 'h1', url: 'https://hooks.example.com/briefs', events: ['brief.ready'], created: '2026-12-01T00:00:00Z', revoked: null, last_delivery: null }],
      }
      await page.goto('/settings/api')
      const address = page.locator('code', { hasText: '/api/v1' })
      const [scroll, client] = await address.evaluate((el) => [el.closest('p')!.scrollWidth, el.closest('p')!.clientWidth])
      expect(scroll, 'API address').toBeLessThanOrEqual(client + 1)
      for (const name of ['Publishing pipeline for the staging and production sites', 'https://hooks.example.com/briefs']) {
        const label = page.getByText(name, { exact: true })
        await label.scrollIntoViewIfNeeded()
        expect((await label.boundingBox())!.width, name).toBeGreaterThan(80)
        // Whole, never cut short.
        const [scroll, client] = await label.evaluate((el) => [el.scrollWidth, el.clientWidth])
        expect(scroll, name).toBeLessThanOrEqual(client + 1)
      }
      await expectNoPageOverflow(page)
    })

    test('each section opens at its own address', async ({ page }) => {
      for (const { slug, heading } of SECTIONS) {
        await page.goto(`/settings/${slug}`)
        await expect(page.getByRole('heading', { level: 1, name: heading, exact: true })).toBeVisible()
        await expectNoPageOverflow(page)
        if (phone) {
          // A phone shows one section at a time, with the way back to the list.
          await expect(page.getByRole('navigation', { name: 'Settings' })).toHaveCount(0)
          await expect(page.getByRole('link', { name: 'Settings', exact: true })).toBeVisible()
        } else {
          const nav = page.getByRole('navigation', { name: 'Settings' })
          await expect(nav.getByRole('link', { name: SECTIONS.find((s) => s.slug === slug)!.label, exact: true })).toHaveAttribute('aria-current', 'page')
        }
      }
    })

    test('Settings lists its sections and opens each one', async ({ page }) => {
      await page.goto('/settings')
      if (phone) {
        // The list on its own; each item opens its section.
        await expect(page).toHaveURL(/\/settings$/)
        const list = page.getByRole('navigation', { name: 'Settings' })
        await expect(list.getByRole('link')).toHaveText(SECTIONS.map((s) => s.label))
        await list.getByRole('link', { name: 'People', exact: true }).click()
        await expect(page).toHaveURL(/\/settings\/people$/)
        await page.getByRole('link', { name: 'Settings', exact: true }).click()
        await expect(page).toHaveURL(/\/settings$/)
      } else {
        // Wider, the list sits beside the first section.
        await expect(page).toHaveURL(/\/settings\/workspace$/)
        const list = page.getByRole('navigation', { name: 'Settings' })
        await expect(list.getByRole('link')).toHaveText(SECTIONS.map((s) => s.label))
        await list.getByRole('link', { name: 'API and webhooks', exact: true }).click()
        await expect(page).toHaveURL(/\/settings\/api$/)
        await expect(page.getByRole('heading', { level: 1, name: 'API and webhooks' })).toBeVisible()
      }
    })

    test('the old addresses lead to their new places', async ({ page }) => {
      for (const { from, to } of OLD) {
        await page.goto(from)
        await expect(page).toHaveURL(new RegExp(`${to.replace(/\//g, '\\/')}$`))
      }
    })

    test('the main menu for each role', async ({ page, api }) => {
      const expected = {
        owner: ['Briefs', 'Shared links', 'How scores work', 'Add site', 'Settings'],
        admin: ['Briefs', 'Shared links', 'How scores work', 'Add site', 'Settings'],
        member: ['Briefs', 'Shared links', 'How scores work'],
        viewer: ['Briefs', 'How scores work'],
        guest: ['Briefs', 'My briefs'],
      } as const
      for (const role of ['owner', 'admin', 'member', 'viewer', 'guest'] as const) {
        api.role = role
        await page.goto(role === 'guest' ? '/my-briefs' : '/briefs')
        await expect(page.getByRole('searchbox').or(page.getByRole('textbox', { name: 'Search briefs and keywords' }))).toBeVisible()
        const names = (await menuLinks(page, size.width)).map((n) => n.trim())
        expect(names, `${role}'s menu`).toEqual(expected[role])
        for (const gone of ['People', 'API and webhooks', 'Usage', 'Scoring']) expect(names).not.toContain(gone)
        // Settings shows only the sections a role can change: none, for anyone but owners and admins.
        await page.goto('/settings/scoring')
        if (role === 'owner' || role === 'admin') await expect(page).toHaveURL(/\/settings\/scoring$/)
        else await expect(page).toHaveURL(role === 'guest' ? /\/(briefs|my-briefs)$/ : /\/how-scores-work$/)
      }
    })

    test('How scores work says which split the workspace uses and has no steppers', async ({ page, api }) => {
      api.split = { coverage: 70, usage: 10, structure: 20 }
      await page.goto('/how-scores-work')
      await expect(page.getByRole('heading', { level: 1, name: 'How scores work' })).toBeVisible()
      await expect(page.getByText('This workspace uses its own split: 70, 10 and 20.')).toBeVisible()
      await expect(page.getByRole('heading', { name: 'AI search score' }).first()).toBeVisible()
      await expect(page.getByRole('heading', { name: 'Worked example' })).toBeVisible()
      await expect(page.getByRole('spinbutton')).toHaveCount(0)
      await expect(page.getByRole('button', { name: /^(More|Less|Increase|Decrease)/ })).toHaveCount(0)
      await expect(page.getByText(/custom weights/i)).toHaveCount(0)
      await expectNoPageOverflow(page)
      await page.getByRole('link', { name: 'Change', exact: true }).click()
      await expect(page).toHaveURL(/\/settings\/scoring$/)
      await expect(page.getByText('Your workspace uses its own split. The default is 65 / 10 / 25.')).toBeVisible()

      api.role = 'viewer'
      await page.goto('/how-scores-work')
      await expect(page.getByText('This workspace uses its own split: 70, 10 and 20.')).toBeVisible()
      await expect(page.getByRole('link', { name: 'Change', exact: true })).toHaveCount(0)

      // A guest cannot read the workspace's settings, so is told no split it may not use.
      api.role = 'guest'
      await page.goto('/how-scores-work')
      await expect(page.getByText("These are the default shares. Open a brief's content score to see the split it uses.")).toBeVisible()
      await expect(page.getByText(/This workspace uses/)).toHaveCount(0)
    })

    test('the content score gives the split as one plain line and links to How scores work', async ({ page, api }) => {
      api.shapeBrief = (b) => ({ ...b, weights: { coverage: 0.7, usage: 0.1, structure: 0.2 } })
      await page.goto(`/briefs/${BRIEF_ID}`)
      // On a phone or tablet the brief opens from the score in the editor bar.
      const chip = page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ })
      if (size.width < 1280) await chip.click()
      await page.locator('.brief-panel [data-opens="score"]').click()
      const line = page.getByText('This brief weights coverage 70, usage 10, structure 20.')
      await expect(line).toBeVisible()
      await expect(page.getByText(/custom weights/i)).toHaveCount(0)
      const how = page.getByRole('link', { name: 'How scores work', exact: true }).last()
      await how.scrollIntoViewIfNeeded()
      await how.click()
      await expect(page).toHaveURL(/\/how-scores-work$/)
    })
  })
}

// Beside the 208 px section list a tablet leaves each section little room: nothing is cut short or spills.
test('sections keep long names and labels whole at tablet widths', async ({ page, api }) => {
  api.workspaceName = 'Northern-Rivers-Plumbing-and-Gutter-Cleaning-Services-Pty-Ltd'
  const whole = async (locator: import('@playwright/test').Locator, what: string) => {
    const [scroll, client] = await locator.evaluate((el) => [el.scrollWidth, el.clientWidth])
    expect(scroll, what).toBeLessThanOrEqual(client + 1)
  }
  for (const width of [640, 768, 1024]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/settings/usage')
    await whole(page.getByText('API token “Publishing pipeline with a long name” (Sam Owner)', { exact: true }), `usage label at ${width}`)

    await page.goto('/settings/workspace')
    await whole(page.getByText(`Export or delete ${api.workspaceName}.`), `workspace heading at ${width}`)
    await whole(page.getByText(/^Deletes everything in/), `delete note at ${width}`)

    await page.goto('/settings/scoring')
    const text = page.getByText('Structure', { exact: true }).locator('..')
    expect((await text.boundingBox())!.width, `scoring text at ${width}`).toBeGreaterThan(200)
    await expectNoPageOverflow(page)
  }
})
