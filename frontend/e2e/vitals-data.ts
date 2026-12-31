import type { Vitals, VitalsList, VitalsPage, VitalsRow, VitalsStanding } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { SITE } from './opportunities-data.ts'

// The Core Web Vitals screen (decision 0199). Every figure is made up.

const HOME = 'https://www.example.com'
const weeks = Array.from({ length: 30 }, (_, n) => ({ day: new Date(Date.UTC(2026, 5, 6 + n * 7)).toISOString().slice(0, 10), lcp: 3400 - n * 40, inp: 260 - n * 3, cls: Number((0.14 - n * 0.003).toFixed(2)) })).filter((_, n) => n !== 9)
const GOOD: Vitals = {
  state: 'passes', lcp: 2240, inp: 173, cls: 0.05, ratings: { lcp: 'good', inp: 'good', cls: 'good' },
  spread: { lcp: [0.81, 0.13, 0.06], inp: [0.84, 0.12, 0.04], cls: [0.9, 0.06, 0.04] }, first_day: '2026-11-29', last_day: '2026-12-26', measured: '', checked: '2026-12-29T05:00:00Z', error: '', history: weeks,
}
const SLOW: Vitals = { ...GOOD, state: 'fails', lcp: 4600, inp: 310, ratings: { lcp: 'poor', inp: 'improve', cls: 'good' }, spread: { ...GOOD.spread, lcp: [0.42, 0.3, 0.28] } }
export const NONE: Vitals = { ...GOOD, state: 'none', lcp: null, inp: null, cls: null, ratings: { lcp: '', inp: '', cls: '' }, spread: {}, first_day: null, last_day: null, history: [] }
const none = { passes: 0, fails: 0, unsure: 0, none: 0, unknown: 0 }
export const STANDING: VitalsStanding = {
  ready: true, on: true, reading: false, problem: '', pages: 120, origin: HOME, site: { phone: GOOD, desktop: SLOW },
  shares: {
    phone: { pages: { passes: 14, fails: 9, unsure: 3, none: 90, unknown: 4 }, clicks: { passes: 610, fails: 240, unsure: 20, none: 126, unknown: 4 } },
    desktop: { pages: { ...none, passes: 20, none: 100 }, clicks: { ...none, passes: 700, none: 300 } },
  },
}
const row = (n: number, of: Vitals, more: Partial<VitalsRow> = {}): VitalsRow => ({ id: `page-${n}`, address: `${HOME}/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, clicks: 300 - n * 40, state: of.state, lcp: of.lcp, inp: of.inp, cls: of.cls, ratings: of.ratings, ...more })
export const LIST: VitalsList = {
  rows: [row(1, GOOD), row(2, SLOW), row(3, NONE), row(4, NONE, { state: 'unknown' }), row(5, NONE, { state: 'unsure', cls: 0.31, ratings: { lcp: '', inp: '', cls: 'poor' }, title: '' })],
  total: 120, page: 1, page_size: 50,
}
export const PAGE: VitalsPage = { id: 'page-2', address: `${HOME}/guides/gutter-guide-2/`, title: 'How to look after your gutters, part 2', clicks: 220, phone: SLOW, desktop: { ...NONE, history: weeks.slice(0, 20) } }

export function fillVitals(api: MockApi) {
  api.sites = [SITE]
  api.vitals = structuredClone({ standing: STANDING, list: LIST, page: PAGE })
}
