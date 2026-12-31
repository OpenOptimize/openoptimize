import { describe, expect, it } from 'vitest'
import { howMany, nothing, toSite } from '@/lib/across'
import { whyLeft } from '@/lib/all-sites'
import type { AcrossSites, OfSite } from '@/lib/types'

const of = (now: number, before: number) => ({ site_id: 'a', now: { clicks: now }, before: { clicks: before } }) as OfSite
const found = (more: Partial<AcrossSites>) => ({ counted: ['a'], even: true, counting: false, top: 0, ...more }) as AcrossSites
const dates = { period: { start: '2026-11-03', end: '2026-11-30' }, before: null } as AcrossSites['dates']

describe('several sites together', () => {
  it('says in how many of them it went that way', () => {
    expect(howMany([of(1, 5)], 'fell')).toBe('1 site')
    expect(howMany([of(1, 5), of(0, 2)], 'fell')).toBe('2 sites')
    expect(howMany([of(1, 5), of(3, 2), of(2, 2)], 'fell')).toBe('Fell in 1 of 3 sites')
    expect(howMany([of(9, 5), of(1, 2)], 'rose')).toBe('Rose in 1 of 2 sites')
  })
  it('leads to the site on the same dates', () => {
    expect(toSite('a', 'a & b', 'competing', dates, 'usa')).toBe('/sites/a/search-console?by=queries&q=a+%26+b&open=a+%26+b&range=2026-11-03_2026-11-30&compare=none&country=usa')
    expect(toSite('a', 'x', 'pages', null)).toBe('/sites/a/search-console?by=pages&q=x&open=x')
  })
  it('says why there is nothing', () => {
    expect(nothing(found({ counted: [], counting: true }), 'pages', 'fell', '')).toBe('Figures are still being added up')
    expect(nothing(found({ counted: [] }), 'pages', 'fell', '')).toBe('No sites with figures for all of these dates')
    expect(nothing(found({}), 'pages', 'rose', '')).toBe('No pages rose')
    expect(nothing(found({}), 'competing', 'fell', '')).toBe('No two sites compete for a search')
    expect(nothing(found({}), 'searches', 'fell', 'x')).toBe('No searches match')
  })
  it('says why a site is left out without its figures at hand', () => {
    expect(whyLeft({ site_id: 'a', why: 'stopped', by: [] }, () => '', null)).toBe('its figures end before these dates do')
    expect(whyLeft({ site_id: 'a', why: 'waiting', by: [] }, () => '', null)).toBe('no figures yet')
  })
})
