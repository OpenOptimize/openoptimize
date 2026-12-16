import { describe, expect, it } from 'vitest'
import { addedIn } from '../src/lib/format'

describe('addedIn', () => {
  it('finds an added text that merged into a term under another spelling', () => {
    const term = { term: 'hot-water widget repairs', variants: ['hot-water widget repairs', 'hot water widget repair'] }
    expect(addedIn(term, ['hot-water widget repairs', 'hot water widget repair'])).toEqual([
      'hot-water widget repairs',
      'hot water widget repair',
    ])
  })
  it('finds an added text that merged into the keyword', () => {
    const term = { term: 'hot water system installation cost', variants: ['hot water system installation cost', 'hot water system installation costs'] }
    expect(addedIn(term, ['hot water system installation costs', 'gas hot water'])).toEqual(['hot water system installation costs'])
  })
  it('ignores case and spaces around the text', () => {
    expect(addedIn({ term: 'pipe relining', variants: ['pipe relining'] }, [' Pipe Relining '])).toEqual([' Pipe Relining '])
  })
  it('finds nothing for a term you did not add', () => {
    expect(addedIn({ term: 'drain camera', variants: ['drain camera', 'drain cameras'] }, ['pipe relining'])).toEqual([])
  })
})
