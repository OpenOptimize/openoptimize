import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fillReports, siteLink, siteReport } from './view-data.ts'

// Reports put together for a site (decision 0233): building one, sending it, and reading it.

test.beforeEach(({ api }) => fillReports(api))

test('a report starts from what is on screen, and is built from the sections chosen', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?country=aus&range=91')
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  await page.getByRole('link', { name: 'Build a report' }).click()
  await page.getByRole('button', { name: 'Build report' }).click()
  await expect(page.getByRole('alert')).toHaveText('Give the report a title.')
  await page.getByLabel('Title', { exact: true }).fill('For Kim')
  await page.getByRole('button', { name: 'Take out Totals and chart' }).click()
  await page.getByRole('button', { name: 'Take out Top pages' }).click()
  await page.getByRole('button', { name: 'Notes', exact: true }).click()
  await page.getByLabel('Note', { exact: true }).fill('It went well.')
  await page.getByRole('button', { name: 'Move Notes up' }).click()
  await page.getByLabel('Heading for Top queries').fill('What people searched')
  await page.getByRole('button', { name: 'Fixed' }).click()
  await page.getByRole('button', { name: 'Build report' }).click()
  await expect(page.getByRole('heading', { name: 'November in search' })).toBeVisible()
  expect(api.siteReportsSent).toEqual([['POST', '/sites/s1/site-reports', {
    title: 'For Kim', fixed: true,
    about: { measures: ['clicks', 'impressions', 'ctr', 'position'], type: 'web', range: '28', compare: 'previous', country: 'aus', device: '', only: [], mark: true },
    sections: [{ kind: 'totals', heading: '', rows: 10, text: '' }, { kind: 'notes', heading: '', rows: 10, text: 'It went well.' }, { kind: 'queries', heading: 'What people searched', rows: 10, text: '' }],
  }]])
})

test('what a section needs is said before it is saved', async ({ page, api }) => {
  api.siteReports.reports = [siteReport({ sections: [{ kind: 'queries_up', heading: '', rows: 10, text: '' }] })]
  await page.goto('/sites/s1/site-reports/r1/edit')
  await page.getByRole('checkbox', { name: 'Clicks' }).uncheck()
  await expect(page.getByText('This needs clicks, and dates to compare with.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Queries that fell' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('alert').last()).toContainText('Take out “Queries that rose”')
  expect(api.siteReportsSent).toEqual([])
})

test('a report is sent as a link, and deleted with it', async ({ page, api }) => {
  await page.goto('/sites/s1/site-reports')
  await page.getByRole('link', { name: 'November in search' }).click()
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  await page.getByLabel('Who is it for?').fill('Kim')
  await page.getByRole('button', { name: 'Create link' }).click()
  await expect(page.getByLabel('Link', { exact: true })).toHaveValue(/\/view\/view-token$/)
  expect(api.siteLinksSent).toEqual([['POST', '/sites/s1/links', { name: 'Kim', ends: null, report_id: 'r1' }]])
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Delete this report' }).click()
  await expect(page.getByText('1 link to it will stop working.')).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('No reports yet')).toBeVisible()
})

test('a link to a report is in the list of links, and leads to it', async ({ page, api }) => {
  api.siteLinks.links = [siteLink({ shows: null, report_id: 'r1', report: 'November in search' })]
  await page.goto('/links')
  const list = page.getByRole('region', { name: 'Shared links' })
  await expect(list.getByRole('link', { name: 'November in search, Example' })).toHaveAttribute('href', '/sites/s1/site-reports/r1')
  await list.getByRole('button', { name: 'Change' }).click()
  await page.getByLabel('Who is it for?').fill('Alex')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  expect(api.siteLinksSent).toEqual([['PUT', '/site-links/v1', { name: 'Alex', ends: null, report_id: 'r1', email: null }]])
})

test('whoever has the link reads the report, with nothing of the app', async ({ page, api }) => {
  api.view = { ...api.view!, report: true }
  await page.goto('/view/view-token')
  await expect(page.getByRole('heading', { name: 'November in search' })).toBeVisible()
  await expect(page.getByText('Next month: the buying guide')).toBeVisible()
  await expect(page.getByText('Figures as they were on')).toBeVisible()
  const pages = page.getByRole('region', { name: 'Top pages' })
  await expect(pages.getByRole('link', { name: /How to look after your gutters/ })).toHaveAttribute('href', 'https://www.example.com/guides/gutters/')
  await expect(page.getByRole('region', { name: 'Queries that fell' })).toContainText('None for these dates.')
  await expect(page.getByRole('navigation')).toHaveCount(0)
  // It asks for the report and nothing else of the site.
  expect(api.viewAsked.filter(([what]) => !['', 'report', 'site-icons'].includes(what))).toEqual([])
})

test('a live report’s link is emailed on a schedule, and the list says when', async ({ page, api }) => {
  api.siteReports.reports = [siteReport({ fixed: false, kept_at: null })]
  await page.goto('/sites/s1/site-reports/r1')
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  await page.getByRole('checkbox', { name: 'Email it on a schedule' }).check()
  await page.getByRole('button', { name: 'Create link' }).click()
  await expect(page.getByRole('dialog').getByRole('alert')).toHaveText('Add an email address, or turn the schedule off.')
  await page.getByLabel('To', { exact: true }).fill('kim@example.com, alex@example.com')
  await page.getByLabel('How often').selectOption('week')
  await page.getByLabel('On', { exact: true }).selectOption('Tuesday')
  await page.getByRole('button', { name: 'Create link' }).click()
  await expect(page.getByLabel('Link', { exact: true })).toBeVisible()
  expect(api.siteLinksSent[0]![2]).toEqual({ name: '', ends: null, report_id: 'r1', email: { to: ['kim@example.com', 'alex@example.com'], every: 'week', day: 2 } })
  await page.goto('/links')
  await expect(page.getByRole('img', { name: 'Emailed every week to 2 people. Next on 4 Jan 2027.' })).toBeVisible()
})

test('without mail set up, the form says so and the link still works', async ({ page, api }) => {
  api.cannotEmail = 'Email isn’t set up on this install.'
  api.siteReports.reports = [siteReport({ fixed: false, kept_at: null })]
  await page.goto('/sites/s1/site-reports/r1')
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  await expect(page.getByText('Email isn’t set up on this install.')).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'Email it on a schedule' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Create link' }).click()
  await expect(page.getByLabel('Link', { exact: true })).toBeVisible()
})

test('an email’s last link stops it only when the button is pressed', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/stop-emails#mail-token')
  const stop = page.getByRole('button', { name: 'Stop these emails' })
  await expect(stop).toBeVisible()
  expect(api.stopped).toEqual([])
  await stop.click()
  await expect(page.getByRole('heading', { name: 'You won’t get these emails any more' })).toBeVisible()
  expect(api.stopped).toEqual(['mail-token'])
})

test('it prints on white, every page of it, without the app', async ({ page, api, browserName }) => {
  test.skip(browserName !== 'chromium', 'Only Chromium makes a PDF')
  api.view = { ...api.view!, report: true }
  for (const at of ['/view/view-token', '/sites/s1/site-reports/r1']) {
    await page.goto(at)
    await expect(page.getByText('Figures as they were on')).toBeVisible()
    await page.emulateMedia({ media: 'print' })
    await expect(page.getByRole('button', { name: /Print/ })).toBeHidden()
    await expect(page.getByRole('button', { name: /Make a picture/ })).toBeHidden()
    // The whole report is laid out, not only what fits the window.
    const [page_, shown] = await page.evaluate(() => [document.body.scrollHeight, document.querySelector('article')!.scrollHeight])
    expect(page_).toBeGreaterThanOrEqual(shown!)
    await page.emulateMedia({ media: null })
    const pdf = await page.pdf({ format: 'A4', printBackground: true, preferCSSPageSize: true })
    expect((pdf.toString('latin1').match(/\/Type\s*\/Page\b/g) ?? []).length).toBeGreaterThan(1)
    if (process.env.KEEP_PDF) (await import('node:fs')).writeFileSync(`${process.env.KEEP_PDF}/${at.startsWith('/view') ? 'link' : 'app'}.pdf`, pdf)
  }
})

for (const width of [360, 390, 768, 1440]) {
  test(`the report, the list and the builder fit at ${width} px`, async ({ page, api }) => {
    api.view = { ...api.view!, report: true }
    await page.setViewportSize({ width, height: 844 })
    for (const at of ['/view/view-token', '/sites/s1/site-reports/r1', '/sites/s1/site-reports', '/sites/s1/site-reports/r1/edit']) {
      await page.goto(at)
      await expect(page.getByText(at.endsWith('edit') ? 'Limit to' : 'November in search').first()).toBeVisible()
      await expectNoPageOverflow(page)
    }
  })
}

test('a report with no figures left can still be changed or deleted', async ({ page, api }) => {
  api.reportSeen = null
  api.reportProblem = 'Google gives no such figures.'
  await page.goto('/sites/s1/site-reports/r1')
  await expect(page.getByText('Google gives no such figures.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete this report' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Share' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Edit' }).click()
  await expect(page.getByLabel('Title')).toHaveValue('November in search')
})

test('the keyboard keeps its place, and leaving with changes is asked about', async ({ page }) => {
  await page.goto('/sites/s1/site-reports/r1/edit')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('Move Top queries up').press('Enter')
  await expect(button('Move Top queries down')).toBeFocused()
  await button('Take out Top queries').press('Enter')
  await expect(button('Take out Headline figures')).toBeFocused()
  await button('Take out Headline figures').press('Enter')
  await expect(button('Headline figures')).toBeFocused()
  let asked = ''
  page.once('dialog', (d) => { asked = d.message(); void d.dismiss() })
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await expect.poll(() => asked).toContain('isn’t saved')
  await expect(page).toHaveURL(/\/edit$/)
  page.once('dialog', (d) => void d.accept())
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await expect(page).toHaveURL(/\/settings/)
})
