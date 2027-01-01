import { describe, expect, it } from 'vitest'
import { moved, verdict } from '../src/lib/seo-tests'
import type { SeoTest, SeoTestResult } from '../src/lib/types'

const test: SeoTest = { id: 't', name: 'x', changed: '2026-10-20', weeks: 2, ready: '2026-11-03', over: true, pages: [], by: '', brief: null, revision: null, score: null, score_before: null }
const n = (clicks: number) => ({ clicks, impressions: 100, ctr: null, position: null })
const result = (more: Partial<SeoTestResult>): SeoTestResult => ({ state: 'none', before: { start: '', end: '' }, after: { start: '', end: '' }, low: null, high: null, similar_change: null, weeks: 4, now: null, was: null, pages: [], similar: [], unread: 0, young: [], cut_short: 0, updates: [], changes: [], ...more })

describe('what an SEO test says', () => {
  it('gives a range and never one figure', () => {
    expect(verdict(result({ state: 'down', low: -0.312, high: -0.04 }), test)).toMatchObject({ text: '−31% to −4% clicks', tone: 'over' })
    expect(verdict(result({ state: 'none', low: -0.1, high: 0 }), test)).toMatchObject({ text: 'No clear effect', why: 'Somewhere from −10% to 0%' })
  })
  it('never shows 0% in the range of an effect', () => {
    expect(verdict(result({ state: 'up', low: 0.0004, high: 0.09 }), test).text).toBe('+0.1% to +9% clicks')
    expect(verdict(result({ state: 'down', low: -0.2, high: -0.004 }), test).text).toBe('−20% to −0.4% clicks')
  })
  it('says what is missing when it can’t tell', () => {
    expect(verdict(result({ state: 'early' }), test).why).toBe('Needs figures up to 3 Nov 2026')
    expect(verdict(result({ state: 'short' }), test).why).toBe('Only 4 weeks of figures for all these pages before it. It takes 6')
  })
  it('says nothing of a rise from no clicks', () => {
    expect(moved(result({ now: n(12), was: n(0) }))).toBe('')
    expect(moved(result({ now: n(12), was: n(10) }))).toBe('+20%')
  })
})
