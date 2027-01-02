import type { ReportAnswer, ReportInfo, ReportList, ReportRow, ReportSetting } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { LIST, one, SITE } from './opportunities-data.ts'
import { fill as fillSearchConsole } from './search-console-data.ts'

// The Reports screen (decision 0150). Every figure is made up.

const setting = (name: string, label: string, usual: number, help = ''): ReportSetting => ({ kind: 'number', name, label, help, default: usual, least: 1, most: 1000, whole: true, options: [] })
export const INFO: ReportInfo = {
  key: 'close-to-the-top', title: 'Close to the top', about: 'Searches just below the top results, where a small gain could bring more clicks', needs_search: true, dates: true,
  settings: [setting('first', 'From position', 4), setting('last', 'To position', 20), setting('impressions', 'Minimum impressions', 100), setting('goal', 'Position to reach', 3, 'Extra clicks are estimated from how often people click on your site at this position.')],
}
export const row = (n: number, more: Partial<ReportRow> = {}): ReportRow => ({
  id: `how to clean a gutter without a ladder ${n}`, name: `how to clean a gutter without a ladder ${n}`, on: 'query', values: { extra: 40 - n, clicks: 20, impressions: 1500, ctr: 0.0133, position: 8.2 },
  address: `https://www.example.com/guides/gutter-guide-${n}/`, why: 'Position 8.2, with 1,500 impressions. At position 3, 1,500 × 4.0% is about 60 clicks. It gets 20 now.', page: one(n), ...more,
})
const column = (key: string, label: string, kind: 'count' | 'percent' | 'position' = 'count') => ({ key, label, kind, help: '' })
export const ANSWER: ReportAnswer = {
  report: INFO, settings: { first: 4, last: 20, impressions: 100, goal: 3 }, search: { ...LIST.search!, compare: '', before: null },
  card: { value: 1240, kind: 'count', label: 'more clicks in 28 days', sentence: 'If all 3 searches reached position 3. An estimate.' },
  columns: [column('extra', 'Extra clicks'), column('clicks', 'Clicks'), column('impressions', 'Impressions'), column('ctr', 'CTR', 'percent'), column('position', 'Position', 'position')],
  rows: [row(1), row(2), row(3, { page: null })], total: 3, page: 1, page_size: 50, sort: 'extra', direction: 'desc', on: 'query',
  how: ['Searches with an average position from 4 to 20, shown at least 100 times.'], left_out: ['Google doesn’t say what was searched for 62 of 120 clicks on these dates.'],
  empty: 'No searches at these positions with at least 100 impressions', offer: null, cost: 0.03, cost_paid: 0.005,
}
export const REPORTS: ReportList = { reports: [INFO], saved: [], search: ANSWER.search }

export function fill(api: MockApi) {
  // Its panels ask for a search's figures as the Search Console screen does.
  fillSearchConsole(api)
  api.sites = [structuredClone(SITE)]
  api.reports = structuredClone(REPORTS)
  api.report = structuredClone(ANSWER)
  api.sitePage = { points: [], searches: [] }
}
