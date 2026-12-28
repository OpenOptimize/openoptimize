import type { Page } from '@playwright/test'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'

// Setting a brief up while it is built (issue #452).
const READING = 'Reading a-rather-long-site-name.example, page 3 of 10'
const NOTHING = { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 }
const setUp = (page: Page) => page.getByRole('region', { name: 'Set up this brief' })
const instructions = (page: Page) => setUp(page).locator('.tiptap')
const editor = (page: Page) => page.locator('.card.page .tiptap').first()

for (const width of [375, 1280]) {
  test(`at ${width} px instructions, folder and target are set with the keyboard during a build, and are there when it opens`, async ({ page, api }) => {
    Object.assign(api, { building: true, progress: READING, folders: [{ id: 'f1', name: 'Guides' }, { id: 'f2', name: 'Costs' }], setOnBrief: { writer_brief: NOTHING } })
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByText(`${READING}…`)).toBeVisible()
    await expect(page.getByText(/you can leave this screen/)).toBeVisible()

    await setUp(page).getByLabel('Folder').selectOption('Costs')
    const raise = setUp(page).getByRole('button', { name: 'Raise target' })
    await raise.focus()
    await page.keyboard.press('Enter')
    await page.keyboard.press('Space')
    await expect(setUp(page).getByLabel('Target score', { exact: true })).toHaveText('80')
    await instructions(page).focus()
    await page.keyboard.type('Write for renters.')
    await expect(setUp(page).getByText('Saved', { exact: true })).toBeVisible({ timeout: 6000 })
    expect(api.setOnBrief).toMatchObject({ folder: { id: 'f2' }, target: 80, writer_brief: { revision: 1 } })
    await expectControlsUnclipped(setUp(page))
    await expectNoPageOverflow(page)

    // The build finishes with words typed and not yet saved.
    api.building = false
    await page.keyboard.type(' Keep it short.')
    await expect(editor(page)).toBeVisible({ timeout: 10_000 })
    expect(JSON.stringify(api.setOnBrief.writer_brief)).toContain('Write for renters. Keep it short.')
  })
}

test('when the last words cannot be saved the screen stays, says so, and opens once they are', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING }, refuseInstructions: { status: 503, detail: 'Down' } })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Do not lose this.')
  api.building = false
  await expect(setUp(page).getByRole('alert')).toContainText('Your instructions are not saved. Trying again…')
  await expect(page.getByText('The brief is ready, waiting for this to be saved…')).toBeVisible({ timeout: 6000 })
  await expect(instructions(page)).toContainText('Do not lose this.')
  api.refuseInstructions = null
  await expect(editor(page)).toBeVisible({ timeout: 12_000 })
  expect(JSON.stringify(api.setOnBrief.writer_brief)).toContain('Do not lose this.')
})

test('instructions changed somewhere else are not overwritten, and the brief can be opened without them', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING }, refuseInstructions: { status: 409, detail: 'Changed' } })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Mine.')
  api.building = false
  await expect(setUp(page).getByRole('alert')).toContainText('changed somewhere else')
  await expect(instructions(page)).toContainText('Mine.')
  page.once('dialog', (d) => void d.accept())
  await setUp(page).getByRole('button', { name: 'Open without saving' }).click()
  await expect(editor(page)).toBeVisible()
})

test('a failed build keeps what was typed, and takes more', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING } })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Before.')
  Object.assign(api, { building: false, buildError: 'Only 2 of the ranking pages could be read.' })
  await expect(page.getByText('Only 2 of the ranking pages could be read.')).toBeVisible({ timeout: 6000 })
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  await expect(instructions(page)).toContainText('Before.')
  await page.keyboard.type(' After.')
  await expect.poll(() => JSON.stringify(api.setOnBrief.writer_brief), { timeout: 6000 }).toContain('Before. After.')
})

test('leaving the screen saves the last words first', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING } })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Last words.')
  await page.getByRole('link', { name: 'Shared links' }).click()
  await expect.poll(() => JSON.stringify(api.setOnBrief.writer_brief)).toContain('Last words.')
})

test('a viewer sees the progress and no controls, and a guest only the instructions', async ({ page, api }) => {
  Object.assign(api, { building: true, progress: READING, role: 'viewer' })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByText(`${READING}…`)).toBeVisible()
  await expect(setUp(page)).toHaveCount(0)
  api.role = 'guest'
  await page.reload()
  await expect(instructions(page)).toBeVisible()
  await expect(setUp(page).getByLabel('Folder')).toHaveCount(0)
  await expect(setUp(page).getByRole('button', { name: 'Raise target' })).toHaveCount(0)
})
