import { describe, expect, it } from 'vitest'
import { termHint } from '../src/lib/format'

describe('termHint', () => {
  it('gives the range and the current count', () => {
    expect(termHint({ min: 18, max: 45, count: 3 })).toBe('Use 18–45 times. Currently used 3 times.')
  })
  it('uses the singular for one', () => {
    expect(termHint({ min: 1, max: 1, count: 1 })).toBe('Use 1 time. Currently used 1 time.')
  })
  it('says when a term is not used yet', () => {
    expect(termHint({ min: 2, max: 6, count: 0 })).toBe('Use 2–6 times. Not used yet.')
  })
})
