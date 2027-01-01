import { describe, expect, it } from 'vitest'
import type { SearchUpdate } from '../src/lib/types'
import { between, percent, verdict } from '../src/lib/updates'

describe('what an update did, in words', () => {
  it('never says minus nothing', () => {
    expect([-0.004, 0, 0.004, -0.179, 1.5].map(percent)).toEqual(['no change', 'no change', 'no change', '−18%', '+150%'])
    expect(between({ low: -0.12, high: 0.001 })).toBe('−12% to 0%')
  })
  it('only calls it a change when the server did', () => {
    const said = (state: SearchUpdate['state'], change: number | null) => verdict({ state, change, ready: null } as SearchUpdate)
    expect(said('down', -0.3)).toEqual({ text: 'Clicks down 30%', tone: 'over' })
    // Below what is ordinary on a growing site can still be more clicks than before.
    expect(said('down', 0.07)).toEqual({ text: 'Worse than usual', why: 'Clicks +7%' })
    expect(said('up', -0.02)).toEqual({ text: 'Better than usual', why: 'Clicks −2%' })
    expect(said('down', 0.001)).toEqual({ text: 'Worse than usual', why: 'Clicks didn’t change' })
    expect(verdict({ state: 'none', change: -0.05, ordinary: { low: -0.12, high: 0.14, count: 41 } } as SearchUpdate)).toEqual({ text: 'No clear change', why: 'Clicks −5%. Ordinary here is −12% to +14%' })
    expect(said('short', -0.3).text).toBe('Too little data')
    expect(said('few', null).text).toBe('Too little data')
  })
})
