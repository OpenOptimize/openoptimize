import { describe, expect, it } from 'vitest'
import { changed, figure, inAddress, queue, savedTo, stretchesOf } from '../src/lib/reports'
import type { ReportSetting } from '../src/lib/types'

const setting = (name: string, usual: number): ReportSetting => ({ kind: 'number', name, label: name, help: '', default: usual, least: 1, most: 100, whole: true, options: [] })

describe('a report’s figures', () => {
  it('never draws what isn’t known as 0', () => {
    expect(figure(null, 'count')).toBe('–')
    expect(figure(undefined, 'percent')).toBe('–')
    expect(figure(0, 'count')).toBe('0')
  })
  it('draws each kind its own way', () => {
    expect(figure(12345, 'count')).toBe('12,345')
    expect(figure(0.0834, 'percent')).toBe('8.3%')
    expect(figure(4.04, 'position')).toBe('4.0')
    expect(figure(12, 'change')).toBe('+12')
    expect(figure(-1200, 'change')).toBe('−1,200')
    expect(figure('Steady', 'text')).toBe('Steady')
  })
})

describe('a report’s address', () => {
  it('holds only the settings that aren’t the usual ones', () => {
    const offered = [setting('first', 4), setting('last', 20)]
    expect(changed({ first: 4, last: 20 }, offered)).toBe('')
    expect(JSON.parse(changed({ first: 4, last: 10 }, offered))).toEqual({ last: 10 })
  })
  it('gives every setting, and stands in for what it can’t read', () => {
    const offered = [setting('first', 4), setting('last', 20)]
    expect(inAddress('{"last":10}', offered)).toEqual({ first: 4, last: 10 })
    expect(inAddress('nonsense', offered)).toEqual({ first: 4, last: 20 })
  })
  it('opens a saved one with all it was saved with', () => {
    const to = new URL(savedTo('s1', { id: 'a', report: 'close-to-the-top', name: 'Mine', settings: { last: 10 }, range: '91' }), 'http://x')
    expect(to.pathname).toBe('/sites/s1/reports/close-to-the-top')
    expect(Object.fromEntries(to.searchParams)).toEqual({ saved: 'a', settings: '{"last":10}', range: '91' })
  })
})

describe('the cards', () => {
  it('are asked for two at a time, and one that fails lets the next one go', async () => {
    const turn = queue(2)
    const ends: ((ok: boolean) => void)[] = []
    const work = () => turn(() => new Promise<void>((done, fail) => ends.push((ok) => (ok ? done() : fail(new Error('no'))))))
    const settle = () => new Promise((r) => setTimeout(r))
    const all = [work(), work(), work(), work()].map((p) => p.catch(() => 'failed'))
    await settle()
    expect(ends).toHaveLength(2)
    ends[0]!(false)
    await settle()
    expect(ends).toHaveLength(3)
    ends[1]!(true)
    ends[2]!(true)
    await settle()
    ends[3]!(true)
    expect(await Promise.all(all)).toEqual(['failed', undefined, undefined, undefined])
  })
})

describe('which page led', () => {
  it('joins days next to each other, and stops at a day without any', () => {
    expect(stretchesOf([0, 0, 1, 0, null, 0], 0)).toEqual([[0, 1], [3, 3], [5, 5]])
    expect(stretchesOf([null, null], 0)).toEqual([])
  })
})
