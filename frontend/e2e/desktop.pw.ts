import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, expectControlsUnclipped, expectNoPageOverflow, reachable, test, wheelUntilVisible, within } from './fixtures.ts'

const LISTS = [
  { screen: '/briefs', region: 'Briefs list' },
  { screen: '/links', region: 'Shared links' },
  { screen: '/people', region: 'Workspace people' },
  { screen: '/scoring', region: 'Coverage credit by uses' },
]

for (const size of DESKTOPS) {
  test.describe(`desktop at ${size.width} × ${size.height}`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize(size)
    })

    for (const { screen, region } of LISTS) {
      test(`${screen} fits the window with no sideways scroll`, async ({ page }) => {
        await page.goto(screen)
        const list = page.getByRole('region', { name: region })
        await expect(list.locator('a, td, button').first()).toBeVisible()

        await expectNoPageOverflow(page)
        // At desktop widths the whole table fits; sideways scrolling is for narrow windows.
        expect(await list.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
        // And the list itself is not wider than the card that holds it.
        await expectControlsUnclipped(list)
        // The menu shows its labels, not the icon rail: a labelled link is far wider than an icon.
        const menuLink = page.getByRole('navigation', { name: 'Content' }).getByRole('link', { name: 'Briefs', exact: true })
        expect((await box(menuLink)).width).toBeGreaterThanOrEqual(150)
        await expect(menuLink.getByText('Briefs', { exact: true })).toBeVisible()
      })
    }

    test('the editor shows the page and the brief side by side', async ({ page }) => {
      await page.goto(`/briefs/${BRIEF_ID}`)
      const card = page.locator('.card.page')
      const panel = page.getByRole('complementary', { name: 'Brief' })
      await expect(panel).toBeVisible()
      await expectNoPageOverflow(page)

      const window = { x: 0, y: 0, ...size }
      const cardBox = await box(card)
      const panelBox = await box(panel)
      expect(within(cardBox, window)).toBe(true)
      expect(within(panelBox, window)).toBe(true)
      // The brief sits to the right of the page, not over it, and the page keeps a writing width.
      expect(panelBox.x).toBeGreaterThanOrEqual(cardBox.x + cardBox.width)
      expect(cardBox.width).toBeGreaterThanOrEqual(600)
      // No drawer on desktop: no button to open one, and nothing covering the page.
      await expect(card.getByRole('button', { name: 'Show brief' })).toHaveCount(0)

      for (const name of ['Export', 'Share', 'More']) {
        expect(await reachable(page.getByRole('button', { name, exact: true })), `${name} can be pressed`).toBe(true)
      }
      // The long writer's brief is open by default and comes first, so scroll the sidebar to the score.
      await wheelUntilVisible(page, panel.locator('.brief-scroll'), panel.getByLabel(/^Score \d+ of 100$/))
      expect(await reachable(page.getByRole('textbox', { name: 'Draft' }).getByText('Start at the downpipe'))).toBe(true)
    })
  })
}
