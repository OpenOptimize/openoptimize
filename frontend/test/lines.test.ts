import { describe, expect, it } from 'vitest'
import { searchPicture } from '../src/components/site/ChartPicture'
import { apart, countLine, searchLine } from '../src/components/site/chartLines'
import type { ChartPoint, Numbers } from '../src/lib/types'

const n = (clicks: number): Numbers => ({ clicks, impressions: clicks * 20, ctr: 0.05, position: 4 })
const point = (day: string, clicks: number): ChartPoint => ({ start: day, end: day, now: n(clicks), before: null, before_start: null, before_end: null, part: false })
const points = [point('2026-11-03', 4), point('2026-11-04', 6), point('2026-11-05', 5)]
const visits = (more = {}) => countLine({
  key: 'visits', source: 'Made-up Visits', name: 'Visits', tone: 'brand', now: 900, before: 1200,
  points: [{ start: '2026-11-05', now: 500, before: 700 }, { start: '2026-11-03', now: 400, before: 500 }], ...more,
}, points, false)

describe('lines from several sources on one chart', () => {
  it('puts each on its own scale, by date, with a gap where a source has no day', () => {
    const line = visits()
    expect(line.values).toEqual([400, null, 500])
    expect(line.top).toBeGreaterThanOrEqual(700)
    expect(searchLine('clicks', n(15), null, points, false).top).toBeLessThan(20)
    expect(line.figure).toMatchObject({ value: '900', change: { by: '300', better: false, was: '1,200' } })
  })
  it('claims no change without both, or a gain when the dates are not as long', () => {
    expect(visits({ before: null }).figure.change).toBeNull()
    expect(visits({ now: null }).figure).toMatchObject({ value: '–', change: null })
    expect(countLine({ key: 'v', source: 'V', name: 'V', tone: 'good', now: 2, before: 1, points: [] }, points, true).figure.change!.better).toBeNull()
  })
  it('gives no two lines the same color', () => {
    const drawn = apart([searchLine('clicks', n(1), null, points, false), searchLine('impressions', n(1), null, points, false), visits(), visits({ key: 'more' })])
    expect(new Set(drawn.map((l) => l.tone)).size).toBe(4)
    expect(drawn[0]!.tone).toBe('brand')
  })
  it('names each source in a picture with more than one', () => {
    const figures = { measures: ['clicks' as const], now: n(15), before: null, points, period: { start: '2026-11-03', end: '2026-11-05' }, compared: null }
    const picture = searchPicture({ title: 'Performance', site: { name: 'A', home: '' } }, { ...figures, others: [visits()] }, false)
    expect(picture.figures.map((f) => f.name)).toEqual(['Clicks, Google Search Console', 'Visits, Made-up Visits'])
    expect(picture.source).toBe('Google Search Console, Made-up Visits')
    expect(picture.notes).toContain('Gaps have no figures.')
    expect(searchPicture({ title: 'Performance', site: { name: 'A', home: '' } }, figures, false).figures[0]!.name).toBe('Clicks')
  })
})
