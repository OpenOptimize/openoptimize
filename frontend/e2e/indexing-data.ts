import type { IndexChecking, IndexDetail, IndexList, IndexRow, IndexSitemap, IndexSitemaps } from '../src/lib/types.ts'
import { SITE } from './opportunities-data.ts'
import type { MockApi } from './mock-api.ts'

// The Indexing screen (decision 0196). Every figure is made up.

const HOME = 'https://www.example.com'
export const row = (n: number, more: Partial<IndexRow> = {}): IndexRow => ({
  id: `page-${n}`, address: `${HOME}/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, status: 'indexed', reason: 'Submitted and indexed', clicks: 200 - n * 20,
  crawled: '2026-12-20T04:00:00Z', checked: '2026-12-30T02:00:00Z', changed: '2026-11-02T02:00:00Z', google_address: '', own_address: '', rich: 'PASS', rich_types: ['Breadcrumbs', 'FAQ'], dropped: null, site_url: 'sc-domain:example.com', needs: [], ...more,
})
const OUT: Partial<IndexRow> = { status: 'not-indexed', rich: '', rich_types: [] }
const days = Array.from({ length: 40 }, (_, n) => ({ day: new Date(Date.UTC(2026, 10, 21 + n)).toISOString().slice(0, 10), pages: 120, checked: Math.min(112, 40 + n * 4), indexed: Math.min(88, 34 + n * 3) - (n > 30 ? 6 : 0) })).filter((_, n) => n !== 12)
export const LIST: IndexList = {
  rows: [
    row(1), row(2, { rich: 'FAIL', rich_types: ['Product snippets'] }),
    row(3, { ...OUT, reason: 'Crawled - currently not indexed', dropped: '2026-12-12T00:00:00Z', needs: ['dropped', 'sitemap-out'] }),
    row(4, { ...OUT, reason: 'Duplicate, Google chose different canonical than user', google_address: `${HOME}/guides/gutter-guide-1/`, needs: ['other-address'] }),
    row(5, { ...OUT, reason: 'Page with redirect', title: '', clicks: 0, crawled: null }),
    row(6, { ...OUT, status: 'unknown', reason: '', clicks: 0, crawled: null, checked: null, changed: null }),
  ],
  total: 120, page: 1, page_size: 50, sitemap: '', counts: { indexed: 82, not_indexed: 30, unknown: 8 }, days,
  needs: [{ need: 'dropped', pages: 6, least: false, figures: false }, { need: 'new-out', pages: 3, least: false, figures: false }, { need: 'sitemap-out', pages: 21, least: true, figures: false }, { need: 'other-address', pages: 9, least: false, figures: false }, { need: 'clicks-no-sitemap', pages: null, least: false, figures: true }, { need: 'stale', pages: 0, least: false, figures: false }],
  reasons: [
    { reason: 'Crawled - currently not indexed', indexed: false, pages: 14, meaning: 'Google read the page and chose not to index it.' },
    { reason: 'Duplicate, Google chose different canonical than user', indexed: false, pages: 9, meaning: 'Google thinks another page suits better.' },
    { reason: 'Page with redirect', indexed: false, pages: 7, meaning: 'The address leads to another one.' },
    { reason: 'Submitted and indexed', indexed: true, pages: 80, meaning: 'In Google’s index.' },
    { reason: 'Something new from Google', indexed: true, pages: 2, meaning: '' },
  ],
}
export const CHECKING: IndexChecking = {
  state: 'on', checking: false, next_due: '2026-12-31T08:00:00Z', pages: 120, checked: 112, indexed: 82, outside: 3, waiting: 5, round_days: 1, has_figures: true, now: null,
  properties: [{ site_url: 'sc-domain:example.com', pages: 117, share: 117, checked_today: 40, limit: 2000, used: 640, problem: '', paused_until: null }],
}
const change = { address: '', google_address: '', own_address: '', robots: 'ALLOWED', indexing: 'INDEXING_ALLOWED', fetch: 'SUCCESSFUL', rich: '' }
export const DETAIL: IndexDetail = {
  row: row(3, { ...OUT, reason: 'Crawled - currently not indexed' }),
  meaning: 'Google read the page and chose not to index it. It may later. Make it more useful than what already ranks, and link to it from your other pages.',
  robots: 'ALLOWED', indexing: 'INDEXING_ALLOWED', fetch: 'SUCCESSFUL', crawled_as: 'MOBILE', google_canonical: '', user_canonical: `${HOME}/guides/gutter-guide-3/`, first_checked: '2026-10-01T00:00:00Z', error: '',
  sitemaps: [`${HOME}/sitemap.xml`], linked_from: Array.from({ length: 7 }, (_, n) => `${HOME}/linking-page-${n}/`), link: 'https://search.google.com/search-console/inspect?id=1',
  rich: [{ type: 'FAQ', items: 2, issues: [{ message: 'Missing field “name”', error: true }, { message: 'Missing field “date”', error: false }] }],
  history: [
    { ...change, seen: '2026-12-12T00:00:00Z', status: 'not-indexed', reason: 'Crawled - currently not indexed' },
    { ...change, seen: '2026-11-20T00:00:00Z', status: 'indexed', reason: 'Submitted and indexed', rich: 'PASS' },
    { ...change, seen: '2026-10-01T00:00:00Z', status: 'not-indexed', reason: 'URL is unknown to Google', robots: '', indexing: '', fetch: '' },
  ],
}

const map = (id: string, more: Partial<IndexSitemap>): IndexSitemap => ({
  id, address: `${HOME}/${id}.xml`, within: null, index: false, kind: 'sitemap', pending: false, submitted: '2026-10-01T00:00:00Z', downloaded: '2026-12-29T00:00:00Z', warnings: 0, errors: 0,
  google_pages: null, read: '2026-12-30T00:00:00Z', error: '', holds: 0, away: 0, indexed: 0, not_indexed: 0, unknown: 0, link: 'https://search.google.com/search-console/sitemaps?resource_id=sc-domain%3Aexample.com', ...more,
})
export const SITEMAPS: IndexSitemaps = {
  connected: true, reading: false, checked: '2026-12-30T00:00:00Z', problem: '',
  sitemaps: [
    map('guides', { within: 'sitemap', submitted: null, google_pages: 98, holds: 98, indexed: 71, not_indexed: 22, unknown: 5 }),
    map('news', { within: 'sitemap', submitted: null, warnings: 2, google_pages: 14, holds: 12, away: 2, indexed: 8, not_indexed: 2, unknown: 0 }),
    map('old', { errors: 1, google_pages: 0, error: 'The address answered with error 404.', read: null, holds: null, away: null, indexed: null, not_indexed: null, unknown: null }),
    map('sitemap', { index: true, holds: 110, away: null, indexed: 79, not_indexed: 24, unknown: 5 }),
    map('shop', { pending: true, downloaded: null, holds: 3, unknown: 3 }),
  ],
}

export function fill(api: MockApi) {
  api.sites = [structuredClone(SITE)]
  api.indexing = { checking: structuredClone(CHECKING), list: structuredClone(LIST), detail: structuredClone(DETAIL), sitemaps: structuredClone(SITEMAPS) }
}
