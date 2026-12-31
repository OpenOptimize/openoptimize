import { describe, expect, it } from 'vitest'
import { glyphs, googleToday, marksAt, placeMarks } from '../src/lib/marks'
import type { Mark } from '../src/lib/types'

const mark = (id: string, start: string, end: string | null = start, more: Partial<Mark> = {}): Mark => ({ kind: 'note', id, start, end, title: id, whole_site: true, pages: [], at: null, by: '', brief: null, revision: null, score: null, ...more })
const days = (first: number, last: number) => Array.from({ length: last - first + 1 }, (_, n) => ({ start: `2026-11-${String(first + n).padStart(2, '0')}`, end: `2026-11-${String(first + n).padStart(2, '0')}` }))
const where = (marks: Mark[], points: { start: string; end: string }[]) => placeMarks(marks, points).map((p) => [p.mark.id, p.from, p.to])

describe('where a mark falls', () => {
  it('is on its own day', () => expect(where([mark('a', '2026-11-05')], days(3, 9))).toEqual([['a', 2, 2]]))
  it('is in the week that holds it', () => {
    const weeks = [{ start: '2026-11-02', end: '2026-11-08' }, { start: '2026-11-09', end: '2026-11-15' }]
    expect(where([mark('a', '2026-11-08'), mark('b', '2026-11-09')], weeks)).toEqual([['a', 0, 0], ['b', 1, 1]])
  })
  it('is cut at the edges of the chart', () => expect(where([mark('a', '2026-10-01', '2026-11-04'), mark('b', '2026-11-08', '2026-12-04')], days(3, 9))).toEqual([['a', 0, 1], ['b', 5, 6]]))
  it('goes to the end while it is still going on', () => expect(where([mark('a', '2026-11-08', null)], days(3, 9))).toEqual([['a', 5, 6]]))
  it('is left out when it is on no point, before, after or in a gap', () => {
    const gap = [...days(3, 4), ...days(8, 9)]
    expect(where([mark('a', '2026-11-01'), mark('b', '2026-11-06'), mark('c', '2026-11-20')], gap)).toEqual([])
  })
  it('has no place on a chart with nothing in it', () => expect(where([mark('a', '2026-11-05')], [])).toEqual([]))
})

describe('what is drawn', () => {
  const placed = placeMarks([mark('a', '2026-11-03'), mark('b', '2026-11-04'), mark('c', '2026-11-09'), mark('d', '2026-11-04', '2026-11-04', { kind: 'send' })], days(3, 9))
  it('is one shape for each when there is room', () => expect(glyphs(placed, 20).map((g) => [g.kind, g.n, g.row, g.count])).toEqual([['note', 0, 0, 1], ['note', 1, 0, 1], ['note', 6, 0, 1], ['send', 1, 1, 1]]))
  it('is one shape for those too close to tell apart', () => expect(glyphs(placed, 2).map((g) => [g.kind, g.n, g.count])).toEqual([['note', 0, 2], ['note', 6, 1], ['send', 1, 1]]))
})

it('says what covers a day, and what is beside it when days are a pixel wide', () => {
  const placed = placeMarks([mark('a', '2026-11-03', '2026-11-05'), mark('b', '2026-11-09')], days(3, 9))
  expect(marksAt(placed, 1, 20).map((m) => m.id)).toEqual(['a'])
  expect(marksAt(placed, 4, 20)).toEqual([])
  expect(marksAt(placed, 4, 2).map((m) => m.id)).toEqual(['b'])
})

it('gives the day it is in California', () => {
  expect(googleToday(new Date('2026-12-31T07:59:00Z'))).toBe('2026-12-30')
  expect(googleToday(new Date('2026-12-31T08:01:00Z'))).toBe('2026-12-31')
})
