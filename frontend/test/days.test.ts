import { describe, expect, it } from 'vitest'
import { beside, daysFrom, lengthOf, monthOf, plusDays, spelled, weeksOf } from '../src/lib/days'

describe('days', () => {
  it('counts across months, years and daylight saving', () => {
    expect(plusDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(plusDays('2028-03-01', -1)).toBe('2028-02-29')
    expect(lengthOf({ start: '2026-10-01', end: '2026-10-31' })).toBe(31)
    expect(monthOf('2026-01-31', -1)).toBe('2025-12-01')
  })
  it('sets a month out from Monday', () => {
    const november = weeksOf('2026-11-01')
    expect(november[0]).toEqual([null, null, null, null, null, null, '2026-11-01'])
    expect(november).toHaveLength(6)
    expect(november.flat().filter(Boolean)).toHaveLength(30)
    expect(weeksOf('2027-02-01')).toHaveLength(4)
  })
  it('reads two days, and not the name of a range', () => {
    const range = { start: '2026-11-03', end: '2026-11-30' }
    expect(daysFrom(spelled(range))).toEqual(range)
    expect(daysFrom('last_month')).toBeNull()
  })
  it('finds the dates beside, only with every day held', () => {
    const range = { start: '2026-11-03', end: '2026-11-30' }
    expect(beside(range, 'previous', '2026-10-06')).toEqual({ start: '2026-10-06', end: '2026-11-02' })
    expect(beside(range, 'previous', '2026-10-07')).toBeNull()
    expect(beside(range, 'last_year', '2025-01-01')).toEqual({ start: '2025-11-04', end: '2025-12-01' })
    expect(beside(range, 'none', '2025-01-01')).toBeNull()
  })
})
