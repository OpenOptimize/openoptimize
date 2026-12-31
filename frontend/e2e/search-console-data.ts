import type { Performance, PerformanceRow, PerformanceTable, SitePageRow } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'

// The Search Console screen (decision 0113). Every figure is made up.

export const numbers = (clicks: number, impressions: number, position: number | null) => ({ clicks, impressions, ctr: impressions ? clicks / impressions : null, position })
export const day = (n: number) => new Date(Date.UTC(2026, 10, n)).toISOString().slice(0, 10)
export const own = (n: number, more: Partial<SitePageRow> = {}): SitePageRow => ({
  id: `page-${n}`, address: `https://www.example.com/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, brief: null,
  keyword: `gutter care ${n}`, keyword_source: 'suggested', keyword_better: '', keyword_position: null, keyword_shared: false,
  score: null, score_at: null, score_old: false, score_error: '', score_refused: false, paid: false, now: numbers(20, 400, 4), before: numbers(12, 300, 6), queries: null, ...more,
})
export const row = (name: string, clicks: number, was: number, more: Partial<PerformanceRow> = {}): PerformanceRow => ({ name, short: '', now: numbers(clicks, clicks * 30 + 40, 4.2), before: numbers(was, was * 30 + 40, 6.1), address: '', page: null, ...more })
export const table = (by: PerformanceTable['by'], rows: PerformanceRow[], more: Partial<PerformanceTable> = {}): PerformanceTable => ({ by, rows, total: rows.length, page: 1, page_size: 50, clicks: 60, counted: 'property', absent: false, partial: false, bands: null, cost: 0.03, cost_paid: 0.005, ...more })
export const SCREEN: Performance = {
  search: {
    state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', range: '28', compare: 'previous', spans: { 7: { start: day(24), end: day(30) }, 28: { start: day(3), end: day(30) }, 91: { start: '2026-09-01', end: day(30) }, last_month: { start: '2026-10-01', end: '2026-10-31' }, 487: { start: '2025-08-01', end: day(30) }, all: { start: '2025-06-01', end: day(30) } }, first: '2025-06-01', last: day(30), empty: ['2026-11-12'],
    period: { start: day(3), end: day(30) }, before: { start: '2026-10-06', end: '2026-11-02' }, missing: null, partial: false,
  },
  type: 'web', position: true, lists: ['queries', 'pages', 'countries', 'devices', 'dates'],
  types: [{ id: 'web', part_of: null }, { id: 'web-ai', part_of: 'web' }, { id: 'multimodal', part_of: null }, { id: 'image', part_of: null }],
  countries: [['aus', 'AU'], ['nzl', 'NZ'], ['zzz', '']],
  chart: {
    now: numbers(100, 3900, 5.2), before: numbers(80, 3600, 6), counted: 'property', absent: false, rare_left_out: false,
    points: Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 ? null : numbers(3 + (n % 5), 100 + n * 3, 5 + (n % 3)), before: numbers(2 + (n % 4), 90 + n, 6), before_start: day(n - 25), before_end: day(n - 25), part: false })),
    changing: [{ day: '2026-12-01', ...numbers(2, 60, 5) }, { day: '2026-12-02', ...numbers(1, 30, 5) }],
  },
}

export function fill(api: MockApi) {
  api.sites = [{
    id: 's1', name: 'Example', home: 'https://www.example.com/', is_default: true, scopes: [{ host: 'www.example.com', path: '/', kind: 'include' }], markets: [{ country: 'AU', language: 'en', is_primary: true }],
    sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z', page_count: 120, read_cost_max: 0, find_status: 'done', find_error: '', find_problems: [], found_at: null,
    index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
  }]
  api.performance = structuredClone(SCREEN)
  api.performanceTables = {
    queries: table('queries', [
      row('gutter cleaning', 30, 20, { address: own(1).address, page: own(1) }), row('how to clean gutters without a ladder', 18, 25, { address: own(2).address, page: own(2) }),
      row('gutter guard', 12, 12, { address: 'https://www.example.com/shop/' }),
    ], { bands: { 3: 4, 10: 11, 20: 6, more: 2 }, total: 120 }),
    pages: table('pages', [row(own(1).address, 30, 20, { address: own(1).address, page: own(1) }), row('https://www.example.com/shop/', 9, 4, { address: 'https://www.example.com/shop/' })]),
    countries: table('countries', [row('aus', 50, 40, { short: 'AU' }), row('zzz', 1, 0)]),
    devices: table('devices', [row('mobile', 60, 40), row('desktop', 20, 25)]),
    dates: table('dates', [row(day(30), 4, 3), row(day(29), 6, 2)]),
  }
  api.queryDetail = { now: numbers(30, 900, 4.2), before: numbers(20, 700, 6), points: SCREEN.chart!.points, pages: [row(own(1).address, 28, 20, { page: own(1) }), row('https://www.example.com/shop/', 2, 1)] }
  api.sitePage = { points: SCREEN.chart!.points, searches: [{ query: 'gutter cleaning', ...numbers(20, 400, 3.1) }] }
}
