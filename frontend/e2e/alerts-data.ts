import type { AlertPlace, OwnAlert, OwnTried, AlertCheck, AlertDetail, AlertItem, AlertRow, SitePageRow } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { SITE } from './opportunities-data.ts'

// Alerts (decision 0212). Every figure is made up.

const WHEN = '2026-12-01T03:00:00Z'
const DAY = 86_400_000
export const day = (n: number) => new Date(Date.UTC(2026, 10, 30) - n * DAY).toISOString().slice(0, 10)

export const alert = (n: number, more: Partial<AlertRow> = {}): AlertRow => ({
  id: `a0000000-0000-4000-8000-00000000000${n}`, site: 's1', check: 'search.pages-losing', severity: 'look', status: 'open', title: `${n + 1} pages losing clicks`,
  what: 'Fewer clicks in the 28 days to 30 November 2026 than in the best 28 days of the 24 weeks before, by more than the time of year explains.',
  figure: { name: 'Clicks', now: 120, before: 410, unit: '', better: 'more' }, began: day(9), since: day(0), day: day(0), created: WHEN, changed: WHEN, changed_by: '', snoozed_until: null, over: false, returned: 0, names: [1, 2, 3].map((n) => `https://www.example.com/guides/gutter-guide-${n}/`), kind: 'page', items_total: 14, ...more,
})
export const ROWS: AlertRow[] = [
  alert(1, { check: 'search.clicks-fell', title: 'Clicks fell 34%', what: 'Clicks from 24 November 2026 to 30 November 2026: 812. A usual week before that had 1,230.', figure: { name: 'Clicks in a week', now: 812, before: 1230, unit: '', better: 'more' } }),
  alert(2),
  alert(3, { severity: 'watch', check: 'search.searches-lost', title: '2 searches left the top 10', kind: 'search', names: ['gutter: guard cost', 'how to clean a very high gutter without going up a ladder'], items_total: 2, began: day(3), since: day(3), what: 'Average position in the 14 days to 30 November 2026, against the 28 days before they left.', figure: { name: 'Searches', now: 2, before: null, unit: '', better: '' } }),
  alert(4, { severity: 'good', check: 'search.pages-rising', title: '1 page rising fast', names: ['https://www.example.com/guides/gutter-guide-1/'], items_total: 1, what: 'More clicks in the 14 days to 30 November 2026 than in either 14 days before.', figure: { name: 'Clicks', now: 96, before: 31, unit: '', better: 'more' } }),
  alert(5, { status: 'dismissed', title: '1 page losing clicks', changed_by: 'Sam' }),
]

const page = (n: number): SitePageRow => ({
  id: `page-${n}`, address: `https://www.example.com/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, brief: n === 2 ? 'b1' : null,
  keyword: `gutter care ${n}`, keyword_source: 'suggested', keyword_better: '', keyword_position: 8, keyword_shared: false, score: null, score_at: null, score_old: false, score_error: '', score_refused: false, paid: false,
  now: { clicks: 20, impressions: 500, ctr: 0.04, position: 8 }, before: { clicks: 60, impressions: 700, ctr: 0.08, position: 5 }, queries: null,
}) as unknown as SitePageRow
export const PAGES: AlertItem[] = Array.from({ length: 14 }, (_, i) => ({
  kind: 'page', name: `https://www.example.com/guides/gutter-guide-${i + 1}/`, figures: [{ name: 'Clicks', now: 20 - i, before: 60 - i, unit: '', better: 'more' }], page: i === 2 ? null : page(i + 1),
}))
const SEARCHES: AlertItem[] = ['gutter guard cost', 'how to clean a very high gutter without going up a ladder'].map((name, i) => ({
  kind: 'search', name, page: null, figures: [{ name: 'Position', now: i ? null : 14.2, before: 6.1, unit: 'position', better: 'less' }, { name: 'Impressions a week', now: i ? 0 : 170, before: 225, unit: '', better: 'more' }],
}))
/** Clicks for 91 days, with two of them unknown, and a fall 9 days ago. */
export const SERIES = { name: 'Clicks', unit: '', points: Array.from({ length: 91 }, (_, i) => ({ day: day(90 - i), value: i === 40 || i === 41 ? null : Math.round((i % 7 > 4 ? 90 : 170) * (i > 80 ? 0.6 : 1) + (i * 13) % 17) })) }

export const detail = (row: AlertRow): AlertDetail => {
  const items = row.check === 'search.searches-lost' ? SEARCHES : row.check === 'search.pages-rising' ? PAGES.slice(0, 1) : PAGES
  return {
    ...row, figures: row.figure ? [{ name: 'Pages', now: items.length, before: null, unit: '', better: '' }, row.figure] : [], items, items_total: items.length, series: SERIES,
    notes: ['Each page is compared with its own best 28 days of the 24 weeks before.'], about: 'Says when a page has far fewer clicks than at its best.', check_title: 'Pages losing clicks', cost: 0.03, cost_paid: 0.005,
  }
}

const limit = (name: string, title: string, value: number, usual = value) => ({ name, title, value, usual, least: 1, most: null, whole: true })
export const CHECKS: AlertCheck[] = [
  { name: 'search.clicks-fell', title: 'Clicks fell', about: 'The last 7 days are well below a usual week, and lower than each of the four before.', source: 'Search Console', on: true, limits: [limit('percent', 'Fell by at least (%)', 25), limit('least', 'Fewest clicks lost in a week', 20)], unsure: '', day: day(0) },
  { name: 'search.pages-losing', title: 'Pages losing clicks', about: 'A page has far fewer clicks than in its own best month of the six before.', source: 'Search Console', on: true, limits: [limit('percent', 'Below its best by at least (%)', 50, 40), limit('least', 'Fewest clicks lost in 28 days', 30)], unsure: 'It needs two months of figures without gaps.', day: day(0) },
  { name: 'search.pages-rising', title: 'Pages rising fast', about: 'A page has far more clicks than in either 14 days before.', source: 'Search Console', on: false, limits: [limit('percent', 'Rose by at least (%)', 50)], unsure: '', day: day(0) },
]

export const OWN: OwnAlert = {
  id: 'own-1', name: 'Guides', severity: 'watch', on: true, sentence: 'Clicks fell by at least 25% in 7 days; page contains /guides/', alert: 'a0000000-0000-4000-8000-000000000001',
  rule: { metric: 'clicks', filters: [{ on: 'page', operator: 'contains', value: '/guides/' }], days: 7, test: 'fell', amount: 25, unit: 'percent', against: 'before', least: 0 },
}
/** It would have fired twice, and holds now. */
export const TRIED: OwnTried = {
  sentence: 'Clicks fell by at least 25% in 7 days', unit: '', times: [{ first: day(60), last: day(54) }, { first: day(4), last: day(0) }], unknown: 3, empty: false, notes: [],
  days: Array.from({ length: 90 }, (_, i) => 89 - i).map((n) => ({ day: day(n), now: n > 19 && n < 23 ? null : (n >= 54 && n <= 60) || n <= 4 ? 640 - n : 1000 + (n * 37) % 90, before: 1000, holds: n > 19 && n < 23 ? null : (n >= 54 && n <= 60) || n <= 4 })),
}

const place = (more: Partial<AlertPlace>): AlertPlace => ({
  id: 'place-1', all_sites: false, kind: 'email', person: 'p1', webhook: null, name: '', title: 'sam@example.com', levels: ['look', 'watch', 'good'], on: true,
  when: 'daily', hour: 8, weekday: 0, zone: 'America/New_York', digest: false, sent: '2026-12-01T13:00:00Z', problem: '', ...more,
})
export const PLACES: AlertPlace[] = [
  place({}),
  place({ id: 'place-2', kind: 'slack', person: null, all_sites: true, name: '#seo', title: '#seo', levels: ['look'], when: 'now', digest: true, sent: null, problem: 'Slack refused it (404). The address may have been removed there. Paste a new one.' }),
]

export function fill(api: MockApi, ...more: string[]) {
  api.sites = [structuredClone(SITE), ...more.map((id) => ({ ...structuredClone(SITE), id, name: `Site ${id}`, home: `https://${id}.example/`, is_default: false }))]
  api.alerts = structuredClone(ROWS)
  if (more[0]) api.alerts.push(alert(6, { site: more[0], title: '7 pages losing clicks' }))
  api.alertChecks = structuredClone(CHECKS)
  api.alertPlaces = { places: structuredClone(PLACES), people: [{ id: 'p1', email: 'sam@example.com' }, { id: 'p2', email: 'ada@example.com' }], webhooks: [{ id: 'w1', url: 'https://example.com/hooks/openoptimize' }], mail: true }
  api.ownAlerts = [structuredClone(OWN)]
  api.ownAnswer = structuredClone(TRIED)
}
