import { describe, expect, it } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { leftOutOf } from '../src/components/LeftOut'
import { outReason } from '../src/lib/entities'

const brief = (more: object) => ({ terms: [], ...more }) as unknown as Brief

describe('words left out', () => {
  it('lists the person’s own first, then the builder’s in the order it saved them', () => {
    const dropped = [{ term: 'yeast', pages: 5, out: 'limit' }, { term: 'time', pages: 9, out: 'common' }]
    expect(leftOutOf(brief({ off: [{ term: 'jar', usedBy: 4, at: 2 }], dropped }))).toEqual([{ term: 'jar', pages: 4, out: 'off' }, ...dropped])
  })
  it('has nothing to list for an older brief', () => {
    expect(leftOutOf(brief({}))).toEqual([])
  })
  // The reasons the builder gives, in `Looked` and `left_out` (backend/engine/terms.py).
  it.each(['few', 'limit', 'piece', 'joined', 'keyword', 'shape', 'common', 'place', 'brand', 'repeat', 'phrase'])('has its own words for "%s"', (out) => {
    expect(outReason(out)).not.toEqual(outReason('no such reason'))
  })
})
