import type { Page } from '@playwright/test'
import type { BriefFull } from '../src/lib/types.ts'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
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
    const answers: BriefFull[] = []
    page.on('response', (r) => { if (r.request().method() === 'GET' && r.url().endsWith(`/api/briefs/${BRIEF_ID}`)) void r.json().then((b: BriefFull) => answers.push(b)) })
    api.building = false
    await page.keyboard.type(' Keep it short.')
    await expect(editor(page)).toBeVisible({ timeout: 10_000 })
    expect(JSON.stringify(api.setOnBrief.writer_brief)).toContain('Write for renters. Keep it short.')
    // What the finished brief opened with, not only what the server kept.
    if (width >= 1024) {
      await page.getByRole('button', { name: 'More', exact: true }).click()
      await expect(page.getByRole('dialog').getByText('80', { exact: true })).toBeVisible()
      await page.keyboard.press('Escape')
    }
    if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await page.getByRole('button', { name: /^Instructions:/ }).click()
    await expect(page.getByRole('region', { name: 'Instructions' })).toContainText('Write for renters. Keep it short.')
    // The folder shows in the list of briefs, not in the editor, so this is what the editor was given.
    expect(answers.at(-1)).toMatchObject({ status: 'ready', folder: { id: 'f2', name: 'Costs' }, target: 80 })
  })
}

for (const [who, path] of [['a viewer', `/briefs/${BRIEF_ID}`], ['a share link', `/s/${VIEW_TOKEN}`]] as const) {
  test(`${who} is taken on from the choice of pages to the brief, without a reload`, async ({ page, api }) => {
    Object.assign(api, { role: 'viewer', choosing: [] })
    await page.goto(path)
    await expect(page.getByText('The pages for this brief are still being chosen…')).toBeVisible()
    Object.assign(api, { choosing: null, building: true, progress: READING })
    await expect(page.getByText(`${READING}…`)).toBeVisible({ timeout: 15_000 })
    api.building = false
    await expect(editor(page)).toBeVisible({ timeout: 6000 })
  })
}

test('a folder and target changed somewhere else show here once this screen has saved its own', async ({ page, api }) => {
  const folders = [{ id: 'f1', name: 'Guides' }, { id: 'f2', name: 'Costs' }]
  Object.assign(api, { building: true, folders, setOnBrief: { writer_brief: NOTHING } })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await setUp(page).getByLabel('Folder').selectOption('Costs')
  await setUp(page).getByRole('button', { name: 'Raise target' }).click()
  await expect.poll(() => api.setOnBrief.target).toBe(75)
  await expect(setUp(page).getByText('Saved', { exact: true })).toBeVisible()
  Object.assign(api.setOnBrief, { folder: folders[0], target: 60 })
  await expect(setUp(page).getByLabel('Target score', { exact: true })).toHaveText('60', { timeout: 9000 })
  await expect(setUp(page).getByLabel('Folder')).toHaveValue('f1')
})

test('a delete that fails leaves the brief taking and saving words', async ({ page, api }) => {
  Object.assign(api, { buildError: 'No.', setOnBrief: { writer_brief: NOTHING }, refuseInstructions: { status: 503, detail: 'Down' } })
  await page.route(`**/api/briefs/${BRIEF_ID}`, (route) => (route.request().method() === 'DELETE' ? route.fulfill({ status: 503, json: { detail: 'Down' } }) : route.fallback()))
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Before.')
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByText('The brief could not be deleted. Try again.')).toBeVisible()
  api.refuseInstructions = null
  await instructions(page).focus()
  await page.keyboard.type(' After.')
  await expect.poll(() => JSON.stringify(api.setOnBrief.writer_brief), { timeout: 9000 }).toContain('Before. After.')
})

test('a share link shows the progress a viewer sees, and nothing to set', async ({ page, api }) => {
  Object.assign(api, { building: true, progress: READING })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await expect(page.getByText(`${READING}…`)).toBeVisible()
  await expect(setUp(page)).toHaveCount(0)
})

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
  // Nothing more is taken, since none of it would be saved.
  await expect(instructions(page)).toHaveAttribute('contenteditable', 'false')
  await expect(setUp(page).getByRole('toolbar')).toHaveCount(0)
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

test('nothing can be typed while the brief opens without what was not saved', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING }, refuseInstructions: { status: 503, detail: 'Down' } })
  let opening = false
  let refuse = () => {}
  await page.route(`**/api/briefs/${BRIEF_ID}`, async (route) => {
    if (!opening || route.request().method() !== 'GET') return route.fallback()
    await new Promise<void>((done) => { refuse = done })
    await route.fulfill({ status: 503, json: { detail: 'Down' } })
  })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Before.')
  api.building = false
  await expect(page.getByText('The brief is ready, waiting for this to be saved…')).toBeVisible({ timeout: 6000 })
  opening = true
  page.once('dialog', (d) => void d.accept())
  await setUp(page).getByRole('button', { name: 'Open without saving' }).click()
  await expect(instructions(page)).toHaveAttribute('contenteditable', 'false')
  await expect(setUp(page).getByLabel('Folder')).toBeDisabled()
  await expect(setUp(page).getByRole('button', { name: 'Raise target' })).toBeDisabled()
  // It did not open, so everything takes changes again, and what is there is still to be saved.
  opening = false
  refuse()
  await expect(instructions(page)).toHaveAttribute('contenteditable', 'true')
  await instructions(page).focus()
  await page.keyboard.press('End')
  await page.keyboard.type(' After.')
  api.refuseInstructions = null
  await expect(editor(page)).toBeVisible({ timeout: 12_000 })
  expect(JSON.stringify(api.setOnBrief.writer_brief)).toContain('Before. After.')
})

test('opened without saving while it is building again, the screen takes changes afresh', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING }, refuseInstructions: { status: 409, detail: 'Changed' } })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Mine.')
  Object.assign(api, { building: false, choosing: [] })
  await expect(page.getByText('The pages are ready to choose, waiting for this to be saved…')).toBeVisible({ timeout: 6000 })
  // Someone else chooses the pages, so it is building again by the time this opens it.
  Object.assign(api, { building: true, choosing: null, refuseInstructions: null })
  page.once('dialog', (d) => void d.accept())
  await setUp(page).getByRole('button', { name: 'Open without saving' }).click()
  await expect(instructions(page)).toHaveAttribute('contenteditable', 'true')
  await expect(instructions(page)).not.toContainText('Mine.')
  await expect(setUp(page).getByRole('button', { name: 'Raise target' })).toBeEnabled()
  await instructions(page).focus()
  await page.keyboard.type('Afresh.')
  await expect.poll(() => JSON.stringify(api.setOnBrief.writer_brief), { timeout: 6000 }).toContain('Afresh.')
  api.building = false
  await expect(editor(page)).toBeVisible({ timeout: 10_000 })
})

test('a brief deleted somewhere else as it finishes says so', async ({ page, api }) => {
  Object.assign(api, { building: true, setOnBrief: { writer_brief: NOTHING } })
  let gets = 0
  await page.route(`**/api/briefs/${BRIEF_ID}`, (route) => {
    // The screen hears that it is done, and it is gone by the time it is opened.
    if (route.request().method() !== 'GET' || api.building || ++gets === 1) return route.fallback()
    return route.fulfill({ status: 404, json: { detail: 'Not found' } })
  })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(setUp(page)).toBeVisible()
  api.building = false
  await expect(page.getByText('That brief does not exist.')).toBeVisible({ timeout: 6000 })
})

test('deleting a failed brief whose instructions were changed somewhere else asks nothing more', async ({ page, api }) => {
  Object.assign(api, { buildError: 'No.', setOnBrief: { writer_brief: NOTHING }, refuseInstructions: { status: 409, detail: 'Changed' } })
  await page.route(`**/api/briefs/${BRIEF_ID}`, (route) => (route.request().method() === 'DELETE' ? route.fulfill({ status: 204 }) : route.fallback()))
  let asked = 0
  page.on('dialog', (d) => { asked += 1; void d.dismiss() })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await instructions(page).focus()
  await page.keyboard.type('Mine.')
  await expect(setUp(page).getByRole('alert')).toContainText('changed somewhere else')
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page).toHaveURL(/\/briefs$/)
  expect(asked).toBe(0)
})
