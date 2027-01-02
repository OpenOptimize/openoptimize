import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { searchPicture } from '../src/components/site/ChartPicture'
import { narrowedTo } from '../src/components/view/narrowed'
import { fileName, LOOK, PALETTES, PENS, place, readLook, spoken, titleFor, wrap, type PictureFigure } from '../src/lib/picture'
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
  it('has the data, how they moved, and a gap where a day is missing', () => {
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
  it('leaves words typed into a filter out once the site is hidden', () => {
    const filtered = searchPicture({ ...subject, about: ['Query contains café example'], hiddenAbout: ['Filtered'] }, { ...figures, measures: ['clicks'] }, false)
    expect(spoken('Clicks', filtered, LOOK)).toContain('café example')
    const hidden = spoken('Clicks', filtered, { ...LOOK, hide: true })
    expect(hidden).toContain('Filtered')
    expect(hidden.toLowerCase()).not.toContain('example')
  })
  it('names nothing about the site once it is hidden', () => {
    const look = { ...LOOK, hide: true }
    const title = titleFor(picture, true)
    for (const said of [title, fileName(title, picture, look), spoken(title, picture, look)]) {
      expect(said).not.toMatch(/example|caf|gutter/i)
    }
    expect(fileName(titleFor(picture, false), picture, LOOK)).toBe('cafe-example-gutter-cleaning-by-example-2026-11-03-to-2026-11-04.png')
  })
  it('says a filter was on, and not what it was, once the site is hidden', () => {
    const view = { type: 'web', country: 'AU', device: '', only: [{ on: 'page', operator: 'contains', value: 'https://example.com/blog' }, { on: 'page', operator: 'contains', value: 'guides' }, { on: 'query', operator: 'notContains', value: 'café example' }] } as const
    const filtered = searchPicture({ ...subject, about: narrowedTo({ ...view, only: [...view.only] }), hiddenAbout: narrowedTo({ ...view, only: [...view.only] }, true), notes: ['12 Nov 2026 is missing.'] }, { ...figures, measures: ['clicks'] }, false)
    expect(spoken('', filtered, LOOK)).toContain('https://example.com/blog')
    const said = spoken(titleFor(filtered, true), filtered, { ...LOOK, hide: true })
    expect(said).toContain('Australia. Some URLs only. Some queries left out')
    expect(said).toContain('12 Nov 2026 is missing')
    expect(said.toLowerCase()).not.toMatch(/example|café|guides/)
  })
  it('keeps the dates in the name of a file however long its title is', () => {
    expect(fileName('gutters '.repeat(20), picture, LOOK)).toMatch(/^cafe-example-gutters-.*[a-z]-2026-11-03-to-2026-11-04\.png$/)
  })
  it('says in words what the picture says of its data', () => {
    const said = spoken('Clicks', searchPicture(subject, { ...figures, measures: ['clicks'], compared: { start: '2026-10-06', end: '2026-10-07' }, changing: 1 }, false), LOOK)
    for (const part of ['compared with 6 Oct to 7 Oct 2026', 'The newest days may still change', 'Google Search Console']) expect(said).toContain(part)
    expect(said).not.toContain('..')
  })
  it('says when a point is a week, and when one is too low', () => {
    const week = (day: string, end: string, part: boolean): ChartPoint => ({ ...point(day, n(4, 90, 4)), end, part })
    const said = (points: ChartPoint[]) => searchPicture(subject, { ...figures, points, measures: ['clicks'] }, false).notes
    expect(said([week('2026-11-02', '2026-11-08', false), week('2026-11-09', '2026-11-15', true)])).toEqual(['Each point is a week.', 'Some weeks are missing days, so their totals are low.'])
    expect(said([week('2026-11-02', '2026-11-02', true)])).toEqual([])
    expect(said(figures.points)).toEqual(['Gaps have no data.'])
    // Counted back from the newest day, so the first week of a year has one day.
    expect(said([week('2026-11-01', '2026-11-01', true), week('2026-11-02', '2026-11-08', false)])).toHaveLength(2)
    // Or the week it is beside is short.
    expect(said([{ ...week('2026-11-02', '2026-11-08', false), before: n(1, 9, 4), before_start: '2025-11-03', before_end: '2025-11-09', part_before: true }])).toHaveLength(2)
    // An average isn't low for having fewer days, and a day nobody saw has no position.
    const place = [week('2026-11-02', '2026-11-08', true), { ...week('2026-11-09', '2026-11-15', false), now: n(0, 0, null) }]
    expect(searchPicture(subject, { ...figures, points: place, measures: ['position'] }, false).notes).toEqual(['Each point is a week.', 'Gaps have no data.', 'Some weeks are missing days.'])
    expect(said([{ ...point('2026-11-03', n(4, 90, 4)), before_start: '2026-10-06', before_end: '2026-10-06' }])).toEqual(['Gaps have no data.'])
  })
  it('keeps what was chosen last, and nothing it does not know', () => {
    expect(readLook('{"shape":"tall","mark":false,"theme":"dark"}')).toEqual({ ...LOOK, shape: 'tall', mark: false, theme: 'dark' })
    expect(readLook('{"shape":"round","style":"toString"}')).toEqual(LOOK)
    expect(readLook('nonsense')).toEqual(LOOK)
  })
})

// Every letter is half as wide as the font is high.
const ctx = { font: '', measureText(text: string) { return { width: [...text].length * Number(/(\d+(?:\.\d+)?)px/.exec(this.font)?.[1]) * 0.5 } } } as unknown as CanvasRenderingContext2D

describe('setting text in a picture', () => {
  it('breaks a title with no spaces between letters, and cuts only the last line', () => {
    ctx.font = '700 20px x'
    expect(wrap(ctx, 'あ'.repeat(15), 100, 2)).toEqual(['あ'.repeat(10), 'あ'.repeat(5)])
    expect(wrap(ctx, 'あ'.repeat(25), 100, 2)).toEqual(['あ'.repeat(10), `${'あ'.repeat(9)}…`])
    expect(wrap(ctx, 'one two three four', 100, 2)).toEqual(['one two', 'three four'])
    expect(wrap(ctx, 'short', 100, 2)).toEqual(['short'])
  })
  it('keeps the names apart', () => {
    const figures = ['Clicks', 'Impressions', 'CTR', 'Position'].map((name): PictureFigure => ({ name, value: '1', tone: 'brand', change: null }))
    expect(place(ctx, figures, 324, 200, 28, 324).columns).toBe(2)
  })
  it('never cuts a number short', () => {
    const figure = (value: string, was: string): PictureFigure => ({ name: 'Clicks', value, tone: 'brand', change: { by: was, up: true, better: true, was } })
    for (const value of ['1', '123,456', '4,567,890', '1,234,567,890']) {
      for (const [width, height] of [[528, 300], [324, 125], [688, 300]] as const) {
        const figures = Array.from({ length: 4 }, () => figure(value, value))
        const set = place(ctx, figures, width, height, 40, 240)
        expect(value.length * set.size * 0.5, `${value} in ${width}`).toBeLessThanOrEqual(set.across)
        expect(set.row * Math.ceil(4 / set.columns)).toBeLessThanOrEqual(height)
      }
    }
  })
})
