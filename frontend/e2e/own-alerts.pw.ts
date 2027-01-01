import type { Page } from '@playwright/test'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill } from './alerts-data.ts'

// Alerts someone sets up for a site (decision 0213). Every figure is made up.

test.beforeEach(({ api }) => fill(api))
const start = async (page: Page) => {
  await page.goto('/sites/s1/alerts?tab=settings')
  await page.getByRole('button', { name: 'New alert' }).click()
}
const form = (page: Page) => page.getByRole('dialog')

for (const width of [390, 768, 1440]) {
  test(`the form fits at ${width} px, with its filters and the last 90 days`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await start(page)
    await form(page).getByRole('button', { name: 'Add filter' }).click()
    await form(page).getByLabel('Value').fill('/guides/')
    await expect(form(page).getByText('It would have told you 2 times in the last 90 days.')).toBeVisible()
    await expect(form(page).getByText('3 days can’t be judged')).toBeVisible()
    await expect(form(page).getByText('It holds now, so an alert opens once you save.')).toBeVisible()
    await expectNoPageOverflow(page)
    expect(await form(page).evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  })
}

test('one is tried as it is written, saved, and listed', async ({ page, api }) => {
  await start(page)
  await form(page).getByLabel('Figure').selectOption('impressions')
  await form(page).getByLabel('How much').fill('40')
  await form(page).getByLabel('Period').selectOption('28')
  await form(page).getByRole('button', { name: 'Add filter' }).click()
  await expect(form(page).getByText('Fill in the rest')).toBeVisible()
  await expect(form(page).getByRole('button', { name: 'Save' })).toBeDisabled()
  await form(page).getByLabel('Value').fill('/shop/')
  await expect.poll(() => api.ownTried.at(-1)).toEqual({
    metric: 'impressions', filters: [{ on: 'page', operator: 'contains', value: '/shop/' }], days: 28, test: 'fell', amount: 40, unit: 'percent', against: 'before', least: 0,
  })
  await form(page).getByLabel('Name (optional)').fill('Shop')
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(form(page)).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Shop' })).toBeVisible()
  expect(api.ownAlerts[1]).toMatchObject({ name: 'Shop', severity: 'look', on: true })
})

test('a position is worse or better, by places, and a limit has nothing to compare with', async ({ page, api }) => {
  await start(page)
  await form(page).getByLabel('Figure').selectOption('position')
  await expect(form(page).getByLabel('Change or limit')).toContainText('got worse by at least')
  await expect(form(page).getByLabel('How much')).toHaveValue('3')
  await expect(form(page).getByLabel('Unit')).toHaveCount(0)
  await form(page).getByLabel('Change or limit').selectOption('over')
  await expect(form(page).getByLabel('Compared with')).toHaveCount(0)
  await form(page).getByLabel('How much').fill('10')
  await expect.poll(() => api.ownTried.at(-1)).toMatchObject({ metric: 'position', test: 'over', amount: 10, unit: 'number', against: 'before' })
})

test('one is changed, turned off, and deleted once sure', async ({ page, api }) => {
  await page.goto('/sites/s1/alerts?tab=settings')
  await expect(page.getByRole('link', { name: 'See its alert' })).toHaveAttribute('href', /open=a0000000/)
  await page.getByRole('button', { name: 'Edit Guides' }).click()
  await expect(form(page).getByLabel('Value')).toHaveValue('/guides/')
  await form(page).getByLabel('How much').fill('50')
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(form(page)).toHaveCount(0)
  expect(api.ownAlerts[0]!.rule?.amount).toBe(50)
  await page.getByRole('switch', { name: 'Guides' }).click()
  await expect(page.getByRole('switch', { name: 'Guides' })).not.toBeChecked()
  await page.getByRole('button', { name: 'Edit Guides' }).click()
  await form(page).getByRole('button', { name: 'Delete' }).click()
  expect(api.ownAlerts).toHaveLength(1)
  await form(page).getByRole('button', { name: 'Yes, delete it' }).click()
  await expect(page.getByText('Choose a figure to watch')).toBeVisible()
})

test('why it can’t be tried is said, and so is that nothing matches', async ({ page, api }) => {
  const answer = api.ownAnswer
  api.ownAnswer = 'There are no figures from Search Console yet.'
  await start(page)
  await expect(form(page).getByText('There are no figures from Search Console yet.')).toBeVisible()
  if (typeof answer !== 'string') api.ownAnswer = { ...answer, empty: true, times: [] }
  await form(page).getByRole('button', { name: 'Try again' }).click()
  await expect(form(page).getByText('Nothing matches these filters.')).toBeVisible()
})

test('a level someone chose stays, and an amount means nothing for another figure', async ({ page }) => {
  await start(page)
  await form(page).getByLabel('Level').selectOption('watch')
  await form(page).getByLabel('Unit').selectOption('number')
  await form(page).getByLabel('How much').fill('500')
  await form(page).getByLabel('Figure').selectOption('ctr')
  await expect(form(page).getByLabel('How much')).toHaveValue('')
  await form(page).getByLabel('Change or limit').selectOption('under')
  await expect(form(page).getByLabel('Level')).toHaveValue('watch')
})

test('one that can’t be read any more can be set again', async ({ page, api }) => {
  api.ownAlerts = [{ ...api.ownAlerts[0]!, rule: null, sentence: 'What this watches can’t be read any more. Edit it to set it again.' }]
  await page.goto('/sites/s1/alerts?tab=settings')
  await expect(page.getByRole('switch', { name: 'Guides' })).toBeDisabled()
  await page.getByRole('button', { name: 'Edit Guides' }).click()
  await form(page).getByRole('button', { name: 'Save' }).click()
  await expect(form(page)).toHaveCount(0)
  expect(api.ownAlerts[0]!.rule?.metric).toBe('clicks')
})
