import { describe, expect, it } from 'vitest'
import { addedIn, withoutAdded } from '../src/lib/format'

const merged = { term: 'hot-water widget repairs', variants: ['hot-water widget repairs', 'hot water widget repair'] }

describe('addedIn', () => {
  it('finds an added text that merged into a term under another spelling', () => {
    expect(addedIn(merged, ['hot-water widget repairs', 'hot water widget repair'])).toEqual([
      'hot-water widget repairs',
      'hot water widget repair',
    ])
  })
  it('finds an added text that merged into the keyword', () => {
    const term = { term: 'hot water system installation cost', variants: ['hot water system installation cost', 'hot water system installation costs'] }
    expect(addedIn(term, ['hot water system installation costs', 'gas hot water'])).toEqual(['hot water system installation costs'])
  })
  it('finds an added spelling missing from the variants of a brief built before 0.7.1', () => {
    expect(addedIn({ term: 'hot water system', variants: ['hot water system'] }, ['hot-water system'])).toEqual(['hot-water system'])
  })
  it('finds nothing for a term you did not add', () => {
    expect(addedIn({ term: 'drain camera', variants: ['drain camera', 'drain cameras'] }, ['pipe relining'])).toEqual([])
  })
  it('does not match a different term that only shares words', () => {
    expect(addedIn({ term: 'quartz shield', variants: ['quartz shield'] }, ['quartz shield glass'])).toEqual([])
  })
})

describe('withoutAdded', () => {
  it('drops every added text in the term and keeps the rest, in order', () => {
    expect(withoutAdded(merged, ['gas hot water', 'hot water widget repair', 'hot-water widget repairs', 'pipe relining'])).toEqual([
      'gas hot water',
      'pipe relining',
    ])
  })
})
