import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { searchPicture } from '../src/components/site/ChartPicture'
import { fileName, LOOK, PALETTES, PENS, readLook, spoken, titleFor } from '../src/lib/picture'
import type { ChartPoint, Numbers } from '../src/lib/types'

const n = (clicks: number, impressions: number, position: number | null): Numbers => ({ clicks, impressions, ctr: clicks / impressions, position })
const point = (day: string, now: Numbers | null, before: Numbers | null = null): ChartPoint => ({ start: day, end: day, now, before, before_start: null, before_end: null, part: false })
const figures = {
  now: n(100, 4000, 5), before: n(80, 4100, 7), points: [point('2026-11-03', n(4, 90, 4), n(3, 80, 8)), point('2026-11-04', null)],
  period: { start: '2026-11-03', end: '2026-11-04' }, compared: { start: '2026-11-01', end: '2026-11-02' },
}
const subject = { title: 'gutter cleaning by Example', hidden: 'One query', site: { name: 'Café Example', home: 'https://example.com/' }, about: ['Australia'] }
const picture = searchPicture(subject, { ...figures, measures: ['clicks', 'position'] }, false)

describe('a picture of a chart', () => {
  it('is drawn in the app’s own colors', () => {
    const css = readFileSync(new URL('../src/styles/inset.css', import.meta.url), 'utf8')
    const [dark, light] = css.split(":root[data-theme='light'],\n")
    for (const [theme, from] of [['dark', dark!], ['light', light!]] as const) {
      for (const [token, color] of Object.entries(PALETTES[theme])) expect(from, `${theme} ${token}`).toContain(`--${token}: ${color};`)
    }
    for (const [token, color] of Object.entries(PENS)) expect(dark).toContain(`--${token}: ${color};`)
  })
  it('has the figures, how they moved, and a gap where a day is missing', () => {
    expect(picture.figures[0]).toEqual({ name: 'Clicks', value: '100', tone: 'brand', change: { by: '20', up: true, better: true, was: '80' } })
    expect(picture.lines[0]!.values).toEqual([4, null])
    expect(picture.lines[0]!.before).toEqual([3, null])
  })
  it('puts the best position at the top, and nought clicks at the bottom', () => {
    const [clicks, position] = picture.lines
    expect(clicks!.bottom).toBe(0)
    expect(position!.top).toBeLessThan(position!.bottom)
  })
  it('claims no gain when the dates compared are not as long', () => {
    const uneven = searchPicture(subject, { ...figures, measures: ['clicks', 'position'] }, true)
    expect(uneven.figures.map((f) => f.change?.better)).toEqual([null, true])
  })
  it('names nothing about the site once it is hidden', () => {
    const look = { ...LOOK, hide: true }
    const title = titleFor(picture, true)
    for (const said of [title, fileName(title, picture, look), spoken(title, picture, look)]) {
      expect(said).not.toMatch(/example|caf|gutter/i)
    }
    expect(fileName(titleFor(picture, false), picture, LOOK)).toBe('cafe-example-gutter-cleaning-by-example-2026-11-03-to-2026-11-04.png')
  })
  it('keeps what was chosen last, and nothing it does not know', () => {
    expect(readLook('{"shape":"tall","mark":false,"theme":"dark"}')).toEqual({ ...LOOK, shape: 'tall', mark: false, theme: 'dark' })
    expect(readLook('{"shape":"round","style":"toString"}')).toEqual(LOOK)
    expect(readLook('nonsense')).toEqual(LOOK)
  })
})
