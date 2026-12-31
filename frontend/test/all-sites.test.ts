import { describe, expect, it } from 'vitest'
import { linesOf, matching, overviewOf, sorted, unfairness, whyLeft } from '@/lib/all-sites'
import type { AllSites, LeftSite, Site, SiteFigures } from '@/lib/types'

const site = (id: string, name = id) => ({ id, name, home: `https://${id}.example/` }) as Site
const n = (clicks: number) => ({ clicks, impressions: clicks * 10, ctr: 0.1, position: 5 })
const figures = (id: string, now: number | null, before: number | null, more: Partial<SiteFigures> = {}): SiteFigures => ({ id, state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', first: '2026-01-01', last: '2026-11-30', now: now === null ? null : n(now), before: before === null ? null : n(before), unfair: '', partial: false, clicks: [], clicks_before: [], ...more })
const order = (found: SiteFigures[], by: 'clicks' | 'fall' | 'name', pinned: string[] = []) => sorted(linesOf(['a', 'b', 'c', 'd'].map((i) => site(i)), found, pinned.map((site_id) => ({ site_id, pinned: true, hidden: false }))), by).map((l) => l.site.id)

describe('the order of All sites', () => {
  const found = [figures('a', 10, 12), figures('b', 500, 400), figures('c', 90, 190), figures('d', 5, null)]
  it('puts the most clicks lost first, and one that can’t be compared last', () => expect(order(found, 'fall')).toEqual(['c', 'a', 'b', 'd']))
  it('puts one without figures last by clicks', () => expect(order(found.slice(1), 'clicks')).toEqual(['b', 'c', 'd', 'a']))
  it('keeps pinned sites first, in the same order among themselves', () => expect(order(found, 'clicks', ['a', 'c'])).toEqual(['c', 'a', 'b', 'd']))
})

it('finds a site by any words of its name or address', () => {
  const lines = linesOf([site('x', 'Harbor Gutters'), site('y', 'Harbor Books')], [], [])
  expect(matching(lines, 'books harbor').map((l) => l.site.id)).toEqual(['y'])
  expect(matching(lines, 'x.example').map((l) => l.site.id)).toEqual(['x'])
  expect(matching(lines, ' ')).toHaveLength(2)
})

describe('the way to a site’s Overview', () => {
  const dates = { range: '28', compare: 'previous', spans: {}, first: '2026-01-01', last: '2026-11-30', period: { start: '2026-11-03', end: '2026-11-30' }, before: null, step: 1 } satisfies AllSites['dates']
  it('keeps the name of the dates for a site with the same days', () => {
    expect(overviewOf('a', figures('a', 1, 1), dates)).toBe('/sites/a/overview')
    expect(overviewOf('a', figures('a', 1, 1), { ...dates, range: '91', compare: 'none' })).toBe('/sites/a/overview?range=91&compare=none')
  })
  it('spells the days out for one a day ahead', () => expect(overviewOf('a', figures('a', 1, 1, { last: '2026-12-01' }), dates)).toBe('/sites/a/overview?range=2026-11-03_2026-11-30'))
  it('leaves days the site doesn’t hold to its own screen', () => expect(overviewOf('a', figures('a', 1, null, { last: '2026-11-20' }), dates)).toBe('/sites/a/overview'))
  it('says nothing of dates without figures', () => expect(overviewOf('a', null, dates)).toBe('/sites/a/overview'))
})

it('says why there is nothing to compare', () => {
  expect(unfairness(figures('a', 1, null, { unfair: 'stopped' }))).toBe('No figures after 30 Nov')
  expect(unfairness(figures('a', 1, null, { unfair: 'started' }))).toBe('Figures start 1 Jan 2026')
  expect(unfairness(figures('a', 1, 1))).toBe('')
})

describe('why a site isn’t in the total of its group', () => {
  const why = (w: LeftSite['why'], f: SiteFigures | null = figures('a', 1, null), by: string[] = []) => whyLeft({ site_id: 'a', why: w, by }, (id) => id.toUpperCase(), f)
  it('names the sites it is part of', () => {
    expect(why('inside', null, ['b', 'c'])).toBe('already counted in B, C')
    expect(why('overlaps', null, ['b'])).toBe('shares pages with B')
  })
  it('says what is missing', () => {
    expect(why('waiting', null)).toBe('no figures yet')
    expect(why('waiting', figures('a', null, null, { state: 'counting' }))).toBe('still being added up')
    expect(why('stopped')).toBe('no figures after 30 Nov')
    expect(why('gaps')).toBe('some days are missing')
    expect(why('none')).toBe('no figures for these dates')
  })
})
