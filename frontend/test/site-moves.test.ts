import { describe, expect, it } from 'vitest'
import { changed, clicksNow, movesOf, progress } from '@/lib/site-moves'
import type { MoveReport, Site } from '@/lib/types'

const sites = [{ id: 'a', name: 'Old' }, { id: 'b', name: 'New' }] as Site[]
const report = (more: Partial<MoveReport>) => ({ now: { start: '2026-10-05', end: '2026-10-11' }, counts: {}, clicks: {}, clicks_before: 100, clicks_old: 0, clicks_new: 0, ...more }) as MoveReport

describe('a move', () => {
  it('is named on both of its sites', () => {
    const moves = [{ id: 'm', old: 'a', new: 'b', moved_on: '2026-10-05' }]
    expect(movesOf('a', moves, sites)).toEqual([{ id: 'm', said: 'Moved to New, 5 Oct 2026' }])
    expect(movesOf('b', moves, sites)).toEqual([{ id: 'm', said: 'Moved from Old, 5 Oct 2026' }])
    expect(movesOf('c', moves, sites)).toEqual([])
  })
  it('says how clicks changed, and nothing when that is not known', () => {
    expect([changed(200, 150), changed(200, 250), changed(200, 200)]).toEqual(['25% fewer', '25% more', 'the same'])
    expect([changed(0, 5), changed(null, 5), changed(5, null)]).toEqual(['', '', ''])
    expect([clicksNow(report({ clicks_new: 4 })), clicksNow(report({ clicks_new: null })), clicksNow(report({ clicks_old: null }))]).toEqual([4, null, null])
  })
  it('says how much is across', () => {
    expect(progress(report({ counts: { across: 3, missing: 1 }, clicks: { across: 90, missing: 10 } }))).toBe('3 of 4 old pages are across, with 90% of the clicks before the move.')
    expect(progress(report({ counts: { missing: 1 }, clicks: { missing: 0 } }))).toBe('0 of 1 old page is across.')
    expect(progress(report({ clicks_new: null, counts: { waiting: 2, missing: 1 } }))).toBe('2 old pages have a new page, of 3.')
    expect(progress(report({ clicks_before: null }))).toMatch(/^No figures from before the move/)
    expect(progress(report({}))).toBe('Google showed none of the old pages just before the move.')
  })
})
