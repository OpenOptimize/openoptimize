import { describe, expect, it } from 'vitest'
import { fallOf, reasonOf, some, toPage, toSite } from '@/lib/attention'
import type { SiteFall } from '@/lib/types'

const n = (clicks: number, impressions: number, position: number | null = 8) => ({ clicks, impressions, ctr: impressions ? clicks / impressions : null, position })
const fall = (cause: SiteFall['cause'], before: SiteFall['before'], now: SiteFall['now']): SiteFall => ({ site_id: 'a', period: { start: '2026-11-03', end: '2026-11-30' }, against: { start: '2026-10-06', end: '2026-11-02' }, now, before, lost: before.clicks - now.clicks, beyond: 0, last_year: null, cause, last: '2026-11-30', page: null })

describe('why a site fell', () => {
  it('says how much', () => expect(fallOf(fall('shown', n(4000, 90000), n(2800, 60000)))).toBe('1,200 fewer clicks (30%)'))
  it('shown less', () => {
    expect(reasonOf(fall('shown', n(100, 1000), n(50, 500)))).toBe('Shown 50% less')
    expect(reasonOf(fall('shown', n(100, 1000, 5), n(50, 500, 9.5)))).toBe('Shown 50% less. Position went from 5.0 to 9.5')
  })
  it('clicked less', () => expect(reasonOf(fall('clicked', n(100, 1000, 5), n(50, 1000, 5.4)))).toBe('Clicked less when shown: CTR went from 10.0% to 5.0%'))
  it('both', () => expect(reasonOf(fall('both', n(100, 1000, 5), n(50, 750, 7)))).toBe('Shown 25% less, and CTR went from 10.0% to 6.7%, position from 5.0 to 7.0'))
  it('gone', () => expect(reasonOf(fall('shown', n(100, 1000), n(0, 0, null)))).toBe('Not shown in search at all'))
})

it('names a few and counts the rest', () => {
  expect(some(['A'])).toBe('A')
  expect(some(['A', 'B', 'C'])).toBe('A, B and C')
  expect(some(['A', 'B', 'C', 'D'])).toBe('A, B and 2 more')
})

it('leads to dates the site\'s own screens can show', () => {
  const whole = fall('shown', n(100, 1000), n(50, 500))
  expect(toSite(whole)).toBe('/sites/a/overview?range=2026-11-03_2026-11-30&compare=2026-10-06_2026-11-02')
  // Quiet since the 20th, so as many days before are compared with.
  expect(toSite({ ...whole, last: '2026-11-20' })).toBe('/sites/a/overview?range=2026-11-03_2026-11-20&compare=2026-10-06_2026-10-23')
  const gone = { ...whole, last: '2026-10-30', page: { address: 'https://a.example/b', clicks: 9 } }
  expect(toSite(gone)).toBe('/sites/a/overview?range=all&compare=none')
  expect(toPage(gone)).toBe('/sites/a/search-console?range=all&compare=none&by=pages&open=https%3A%2F%2Fa.example%2Fb')
})
