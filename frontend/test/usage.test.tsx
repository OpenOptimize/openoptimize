// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { api, ApiError, NOT_STARTED_OVER_BUDGET, onOverBudget, type BudgetStanding } from '../src/lib/api'
import { monthName, usd } from '../src/lib/format'
import type { Usage as UsageData } from '../src/lib/types'
import { Usage } from '../src/screens/Usage'
import { BudgetAsk } from '../src/components/BudgetAsk'

const standing: BudgetStanding = { month: '2026-12', budget: 1, spent: 0.9, left: 0.1, estimate: 0.32, can_go_ahead: true }

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => {
  onOverBudget(null)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('shows money in US dollars, with tenths of a cent under a dollar', () => {
  expect(usd(0)).toBe('US$0.00')
  expect(usd(0.006)).toBe('US$0.006')
  expect(usd(0.25)).toBe('US$0.25')
  expect(usd(1234.5)).toBe('US$1,234.50')
  expect(usd(-2)).toBe('-US$2.00')
  expect(monthName('2026-12')).toBe('December 2026')
})

it('asks before going over the budget and sends the go-ahead only when agreed', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(reply(409, { detail: 'This could take the workspace over its monthly budget. Go ahead anyway?', budget: standing }))
    .mockResolvedValueOnce(reply(201, { id: 'brief' }))
  vi.stubGlobal('fetch', fetch)
  const asked: BudgetStanding[] = []
  onOverBudget(async (s) => { asked.push(s); return true })
  expect(await api.post('/briefs', { keyword: 'sourdough' })).toEqual({ id: 'brief' })
  expect(asked).toEqual([standing])
  expect(fetch.mock.calls[0][0]).toBe('/api/briefs')
  expect(fetch.mock.calls[1][0]).toBe('/api/briefs?over_budget=true')
})

it('starts nothing when the person says no, or cannot go ahead', async () => {
  const fetch = vi.fn().mockImplementation(async () => reply(409, { detail: 'Over', budget: standing }))
  vi.stubGlobal('fetch', fetch)
  onOverBudget(async () => false)
  await expect(api.post('/briefs/b/retry')).rejects.toThrow(NOT_STARTED_OVER_BUDGET)
  onOverBudget(async () => true)
  fetch.mockImplementation(async () => reply(409, { detail: 'Over', budget: { ...standing, can_go_ahead: false } }))
  await expect(api.post('/briefs/b/retry')).rejects.toThrow(NOT_STARTED_OVER_BUDGET)
  expect(fetch.mock.calls.every(([path]) => !String(path).includes('over_budget'))).toBe(true)
})

it('leaves other conflicts as they are', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply(409, { detail: 'This brief is already building.' })))
  const failed = await api.post('/briefs/b/retry').catch((e: unknown) => e)
  expect(failed).toBeInstanceOf(ApiError)
  expect((failed as ApiError).message).toBe('This brief is already building.')
})

async function mount(node: ReactNode) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<MemoryRouter>{node}</MemoryRouter>))
  return { host, done: () => { act(() => root.unmount()); host.remove() } }
}

it('shows the estimate and budget left, and only an owner or admin gets Go ahead', async () => {
  const { done } = await mount(<BudgetAsk />)
  try {
    let answer: Promise<boolean> | undefined
    await act(async () => { answer = askNow({ ...standing, can_go_ahead: false }) })
    const text = document.body.textContent ?? ''
    expect(text).toContain('This could go over the monthly budget')
    expect(text).toContain('US$0.32')
    expect(text).toContain('Only an owner or admin can go over the budget')
    expect([...document.querySelectorAll('button')].some((b) => b.textContent === 'Go ahead')).toBe(false)
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === 'OK')!.click() })
    expect(await answer).toBe(false)

    await act(async () => { answer = askNow(standing) })
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === 'Go ahead')!.click() })
    expect(await answer).toBe(true)
  } finally {
    done()
  }
})

/** Ask the mounted dialog, the way a request that met the budget does. */
function askNow(s: BudgetStanding): Promise<boolean> {
  // The dialog registered itself on mount; reach it through a request that meets the budget.
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(reply(409, { detail: 'Over', budget: s }))
    .mockResolvedValueOnce(reply(200, {})))
  return api.post('/x').then(() => true, () => false)
}

const usage: UsageData = {
  workspace_id: 'ws',
  month: '2026-12',
  current_month: '2026-12',
  total: { total: 0.42, kinds: { search: 0.02, answers: 0.39, pages: 0.01 }, calls: 16, cached: 3 },
  briefs: [
    { brief_id: 'b1', label: 'sourdough starter', exists: true, total: 0.4, kinds: { search: 0.02, answers: 0.37, pages: 0.01 }, calls: 14, cached: 2 },
    { brief_id: 'b2', label: 'rye bread', exists: false, total: 0.02, kinds: { search: 0, answers: 0.02, pages: 0 }, calls: 2, cached: 1 },
  ],
  people: [{ user_id: 'u1', token_id: null, label: 'Sam Owner', total: 0.42, kinds: { search: 0.02, answers: 0.39, pages: 0.01 }, calls: 16, cached: 3 }],
  google_units: 0,
  months: [{ month: '2026-11', total: 3.1 }],
  budget: { usd: 10, spent: 0.42, left: 9.58 },
  can_manage_budget: true,
}

it('shows the month so far by brief and person, earlier months, and lets an owner set the budget', async () => {
  vi.spyOn(api, 'get').mockResolvedValue(usage)
  const put = vi.spyOn(api, 'put').mockResolvedValue({ usd: 25, spent: 0.42, left: 24.58 })
  const { host, done } = await mount(<Usage />)
  try {
    const text = host.textContent ?? ''
    expect(text).toContain('December 2026 so far')
    expect(text).toContain('US$0.42')
    expect(text).toContain('sourdough starter')
    expect(text).toContain('rye bread (deleted)')
    expect(text).toContain('Sam Owner')
    expect(text).toContain('November 2026')
    expect(text).toContain('US$9.58 left this month')
    const input = host.querySelector('form[aria-label="Monthly budget"] input') as HTMLInputElement
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    await act(async () => { setter.call(input, '25'); input.dispatchEvent(new Event('input', { bubbles: true })) })
    await act(async () => { (host.querySelector('form[aria-label="Monthly budget"] button') as HTMLButtonElement).click() })
    expect(put).toHaveBeenCalledWith('/usage/budget', { workspace: 'ws', usd: 25 })
    expect(host.textContent).toContain('Budget set to US$25.00 a month.')
  } finally {
    done()
  }
})

it('shows what was sent to Google as units, since Google does not report a cost', async () => {
  vi.spyOn(api, 'get').mockResolvedValue({ ...usage, google_units: 1240 })
  const { host, done } = await mount(<Usage />)
  try {
    expect(host.textContent).toContain('Google language data: 1,240 units of 1,000 characters.')
    expect(host.textContent).toContain('not in these totals or the budget')
  } finally {
    done()
  }
})

// The server's budget is whatever was last saved, and each month has its own figures.
it.each(['after', 'before'])('keeps the month showing when a budget save answers %s that month loads', async (order) => {
  let budget = usage.budget
  const november: UsageData = { ...usage, month: '2026-11', total: { ...usage.total, total: 3.1 } }
  let loadMonth = () => {}
  const month = new Promise<void>((resolve) => { loadMonth = resolve })
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (!path.includes('2026-11')) return { ...usage, budget }
    // What the server knew when it was asked, even if the answer is slow to arrive.
    const answer = { ...november, budget }
    await month
    return answer
  })
  let answerSave = () => {}
  vi.spyOn(api, 'put').mockImplementation(() => new Promise((resolve) => {
    answerSave = () => { budget = { usd: 25, spent: 0.42, left: 24.58 }; resolve(budget) }
  }))
  const { host, done } = await mount(<Usage />)
  const click = (label: string) => act(async () => { [...host.querySelectorAll('button')].find((b) => b.textContent === label)!.click() })
  try {
    await click('Save')
    await click('November 2026')
    if (order === 'after') await act(async () => loadMonth())
    await act(async () => answerSave())
    await act(async () => loadMonth())
    const shown = host.querySelector('section[aria-label="Month so far"]')!.textContent
    expect(shown).toContain('November 2026')
    expect(shown).toContain('US$3.10')
    expect(shown).toContain('US$25.00')
  } finally {
    done()
  }
})

it('tells someone below admin that usage is for owners and admins', async () => {
  vi.spyOn(api, 'get').mockRejectedValue(new ApiError(403, 'Only an owner can see usage'))
  const { host, done } = await mount(<Usage />)
  try {
    expect(host.textContent).toContain('Only an owner or admin can see usage and set the budget.')
    expect(host.querySelector('form')).toBeNull()
  } finally {
    done()
  }
})
