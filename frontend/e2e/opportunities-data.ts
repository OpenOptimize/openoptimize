import type { Idea, IdeaList, Opportunity, OpportunityList, Site } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'

// The Opportunities screen (decision 0114). Every figure is made up.

export const numbers = (clicks: number, impressions: number, position: number | null) => ({ clicks, impressions, ctr: impressions ? clicks / impressions : null, position })
export const one = (n: number, more: Partial<Opportunity> = {}): Opportunity => ({
  id: `page-${n}`, address: `https://www.example.com/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, brief: null,
  keyword: `gutter care ${n}`, keyword_source: 'suggested', keyword_better: '', keyword_position: 8, keyword_shared: false,
  score: null, score_at: null, score_old: false, score_error: '', score_refused: false, paid: false, now: numbers(20, 500, 8), before: numbers(60, 700, 5), queries: null,
  why: ['losing', 'close'], estimate: { clicks: 40, lost: 40, impressions: 500, now: 20, position: 8, then: 50 }, ...more,
})
export const SITE: Site = {
  id: 's1', name: 'Example', home: 'https://www.example.com/', is_default: true, scopes: [{ host: 'www.example.com', path: '/', kind: 'include' }], markets: [{ country: 'AU', language: 'en', is_primary: true }],
  sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z', page_count: 120, read_cost_max: 0, find_status: 'done', find_error: '', find_problems: [], found_at: null,
  index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false,
  limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
}
export const LIST: OpportunityList = {
  rows: [
    one(1),
    one(2, { why: ['close'], before: numbers(18, 480, 9), brief: 'b1', keyword_source: 'brief', score: 62, score_at: '2026-12-20T00:00:00Z', estimate: { clicks: 30, lost: 0, impressions: 500, now: 20, position: 8, then: 50 } }),
    one(3, { why: ['losing'], keyword: '', keyword_source: '', estimate: { clicks: 12, lost: 12, impressions: null, now: null, position: null, then: null } }),
  ],
  total: 3, all: 3, dismissed: 1, pages: 120, unread: 0, page: 1, page_size: 50, rate: 0.1, cost: 0.03, cost_paid: 0.005, scoring: null,
  search: {
    state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', range: '28', compare: 'previous', spans: { 7: { start: '2026-11-24', end: '2026-11-30' }, 28: { start: '2026-11-03', end: '2026-11-30' }, 91: { start: '2026-09-01', end: '2026-11-30' }, last_month: { start: '2026-10-01', end: '2026-10-31' }, 487: { start: '2025-08-01', end: '2026-11-30' }, all: { start: '2025-06-01', end: '2026-11-30' } }, first: '2025-06-01', last: '2026-11-30', empty: ['2026-11-12'],
    period: { start: '2026-11-03', end: '2026-11-30' }, before: { start: '2026-10-06', end: '2026-11-02' }, missing: null, partial: false,
  },
}

export const idea = (keyword: string, impressions: number, more: Partial<Idea> = {}): Idea => ({ keyword, impressions, position: 34.2, address: 'https://www.example.com/guides/gutter-guide-1/', page: 'page-1', title: 'How to look after your gutters, part 1', brief: null, paid: false, ...more })
export const IDEAS: IdeaList = {
  rows: [idea('roof leak repair cost', 640), idea('how to unblock a downpipe without a plumber', 310, { brief: 'b1' }), idea('rainwater tank sizes', 90, { address: 'https://www.example.com/shop/', page: null, title: '' })],
  total: 3, all: 3, dismissed: 1, pages: 120, page: 1, page_size: 50, cost: 0.03, search: LIST.search,
}

export function fill(api: MockApi) {
  api.ideas = structuredClone(IDEAS)
  api.sites = [structuredClone(SITE)]
  api.opportunities = structuredClone(LIST)
  api.sitePage = { points: [], searches: [] }
}
