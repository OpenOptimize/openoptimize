import type { ByKind, Crawled, CrawlerDates, CrawlerHistory, CrawlerLog, LogFile } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { day, fill as fillSite, own, SCREEN } from './search-console-data.ts'

// The Crawlers screen (decision 0187). Every figure is made up.

const kinds = (search: number, answers: number, training: number, seo = 0): ByKind => ({ search, 'ai-answers': answers, 'ai-training': training, seo, preview: 0, other: 0 })
const { spans, first, last, empty, period, before } = SCREEN.search
const DATES = { range: '28', compare: 'previous', spans, first, last, newest: last, empty, period, before } as CrawlerDates
const POINTS = Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 ? null : kinds(20 + n, 8, 5, 2), part: n === 9 }))
const GOOGLE = { id: 'googlebot', name: 'Googlebot', kind: 'search' as const }
const GPT = { id: 'gptbot', name: 'GPTBot', kind: 'ai-training' as const }
const PREVIEW = { id: 'facebook', name: 'Facebook previews', kind: 'preview' as const }

export const HISTORY: CrawlerHistory = {
  dates: DATES, points: POINTS, requests: 42, last: '2026-11-30T09:05:00Z', failed: 3,
  crawlers: [{ ...GOOGLE, requests: 30, last: '2026-11-30T09:05:00Z', status: 200 }, { ...GPT, requests: 12, last: '2026-11-28T21:40:00Z', status: 403 }],
  latest: Array.from({ length: 7 }, (_, n) => ({ at: `2026-11-30T09:0${n}:00Z`, crawler: n === 1 ? 'GPTBot' : 'Googlebot', check: n === 1 ? 'failed' as const : 'verified' as const, status: 200 })),
}
export const CRAWLED: Crawled = {
  state: 'ready', dates: DATES, suspect: false, elsewhere: 0, lost: 0, counting: false, kept_at: '2026-12-01T01:00:00Z', known: [GOOGLE, GPT, PREVIEW],
  chart: { now: kinds(900, 216, 135, 54), before: kinds(800, 100, 150, 60), points: POINTS },
  crawlers: [
    { ...GOOGLE, maker: 'Google', about: 'https://www.example.com/about-the-bot', now: 900, before: 800, errors: 12, pages: 40, last: '2026-11-30T23:41:00Z', checks: { verified: 900, failed: 1, none: 0 } },
    { ...GPT, maker: 'OpenAI', about: '', now: 135, before: 150, errors: 0, pages: 22, last: '2026-11-29T04:10:00Z', checks: { verified: 135, failed: 0, none: 0 } },
    { ...PREVIEW, maker: 'Meta', about: '', now: 4, before: 0, errors: 0, pages: 2, last: '2026-11-20T10:00:00Z', checks: { verified: 0, failed: 0, none: 4 } },
  ],
  statuses: [{ status: 200, now: 1200, before: 1000, pages: 44 }, { status: 404, now: 12, before: 30, pages: 3 }],
}
export const FILE: LogFile = { id: 'f1', name: 'access.log.gz', status: 'done', error: '', counts: { lines: 5000, kept: 420, people: 4500, inner: 0, outside: 80, dates: 0, unreadable: 0 }, found: { new: 400, repeats: 20, late: 0, lost: 0 }, started: '2026-12-01T01:00:00Z' }
export const LOG: CrawlerLog = { on: false, path: '', address: '', public: true, install: 'https://seo.example.com', install_public: true, cloudflare: null, secret: '', received_at: null, received: null, first_kept_at: null, kept_at: null, lost: 0, uploads: [] }

export function fill(api: MockApi) {
  fillSite(api)
  api.crawled = structuredClone(CRAWLED)
  api.crawledPages = {
    total: 120, page: 1, page_size: 50, rows: [
      { at: 'a1', address: own(1).address, page: 'page-1', title: own(1).title, now: 42, before: 30, crawlers: [GOOGLE, GPT], of: 5, last: '2026-11-30T09:05:00Z', status: 200 },
      { at: 'a2', address: 'https://www.example.com/old-guide/', page: null, title: '', now: 12, before: 0, crawlers: [GOOGLE], of: 1, last: '2026-11-29T09:05:00Z', status: 404 },
    ],
  }
  api.missedPages = { total: 2, all: 120, page: 1, page_size: 50, rows: [{ page: 'page-7', at: 'a7', address: own(7).address, title: own(7).title, last: '2026-09-02T10:00:00Z' }, { page: 'page-8', at: 'a8', address: own(8).address, title: own(8).title, last: null }] }
  api.aiReads = {
    total: 3, steps: { read: 80, asked: 3, never: 37 }, visits: { state: 'held', complete: false, missing: 2, unfinished: 0, sampled: 0, held_back: 0, rolled_up: 0, sessions: 34, pages: 6 }, page: 1, page_size: 50, rows: [
      { page: 'page-1', address: own(1).address, title: own(1).title, step: 'read', reads: 12, asks: 14, crawlers: [GPT], of: 3, last: '2026-11-30T09:05:00Z', status: 200, visits: 21 },
      { page: 'page-2', address: own(2).address, title: own(2).title, step: 'asked', reads: 0, asks: 4, crawlers: [GPT], of: 1, last: '2026-11-29T09:05:00Z', status: 403, visits: null },
      { page: 'page-9', address: own(9).address, title: own(9).title, step: 'never', reads: 0, asks: 0, crawlers: [], of: 0, last: null, status: null, visits: 3 },
    ],
  }
  api.unknownAddresses = {
    total: 2, page: 1, page_size: 50, rows: [
      { at: 'www.example.com/gutter-care-part-1/', address: 'https://www.example.com/gutter-care-part-1/', now: 9, before: 0, crawlers: [GPT], of: 1, last: '2026-11-30T09:05:00Z', status: 404, closest: { page: 'page-1', address: own(1).address, title: own(1).title } },
      { at: 'www.example.com/shop/nothing-like-it/', address: 'https://www.example.com/shop/nothing-like-it/', now: 2, before: 0, crawlers: [GPT], of: 1, last: '2026-11-29T09:05:00Z', status: 410, closest: null },
    ],
  }
  api.oneCrawled = { address: own(1).address, row: own(1), search: SCREEN.search, cost: 0.03, cost_paid: 0.005, history: HISTORY }
}
