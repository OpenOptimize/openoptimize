import type { ReportSeen, SharedChart, SharedPublished, SharedTable, SharedTotals, SiteLink, SiteReport } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill as fillFigures, numbers, SCREEN } from './search-console-data.ts'

// A link to a site's figures (decision 0232). Every figure is made up.

const rows = (names: [string, string][]): SharedTable => ({
  rows: names.map(([name, title], n) => ({ name, title, now: numbers(60 - n * 9, 1900 - n * 210, 2.1 + n), before: numbers(48 - n * 6, 1700 - n * 190, 2.9 + n) })),
  total: 120, page: 1, page_size: 50, absent: false, notes: [],
})

export const siteLink = (more: Partial<SiteLink> = {}): SiteLink => ({
  id: 'v1', token: 'view-token', name: 'Kim at Example', site_id: 's1', site: 'Example', report_id: null, report: '', email: null, has_password: false, ends: null, made_by: 'Sam', created: '2026-12-19T01:00:00Z', revoked: null, last_used: '2026-12-20T01:00:00Z',
  shows: { screens: ['chart', 'queries'], measures: ['clicks', 'position'], type: 'web', range: '91', compare: 'last_year', country: 'aus', device: '', only: [{ on: 'page', operator: 'contains', value: '/guides/' }], choose_dates: true, mark: false },
  ...more,
})

export function fill(api: MockApi) {
  fillFigures(api)
  fillOpportunities(api)
  const named = (ids: [string, string][]) => ids.map(([id, name]) => ({ id, name }))
  api.siteLinks = {
    links: [siteLink()],
    types: [
      { id: 'web', position: true, devices: true, screens: named([['chart', 'Totals and chart'], ['queries', 'Queries'], ['pages', 'Pages'], ['countries', 'Countries'], ['devices', 'Devices'], ['dates', 'Dates']]) },
      { id: 'web-ai', position: false, devices: true, screens: named([['chart', 'Totals and chart'], ['pages', 'Pages'], ['countries', 'Countries'], ['dates', 'Dates']]) },
    ],
    countries: [['aus', 'AU'], ['nzl', 'NZ']],
  }
  const { period, before } = SCREEN.search
  api.view = {
    locked: false, brand: null, report: false, site: 'Example', home: 'https://www.example.com/', measures: ['clicks', 'impressions', 'ctr', 'position'], type: 'web', country: '', device: '', only: [], period, before, dates: null, mark: true,
    screens: [{ id: 'chart', name: 'Totals and chart', kind: 'chart' }, { id: 'queries', name: 'Queries', kind: 'table' }, { id: 'pages', name: 'Pages', kind: 'table' }],
  }
  const chart = SCREEN.chart!
  api.viewScreens = {
    chart: { now: chart.now, before: chart.before, points: chart.points.map((p) => ({ ...p, part_before: false })), changing: [{ day: '2026-12-01', now: numbers(2, 60, 5) }], absent: false, notes: ['12 Nov 2026 is missing, so figures can be too low.'] } as SharedChart,
    queries: { ...rows([['gutter cleaning', ''], ['how to clean gutters without a ladder', ''], ['gutter guard', '']]), notes: ['Google leaves rare searches out, so these rows add up to less than the site’s total.'] },
    pages: rows([['https://www.example.com/guides/gutters/', 'How to look after your gutters'], ['https://www.example.com/shop/', '']]),
  }
}

export const siteReport = (more: Partial<SiteReport> = {}): SiteReport => ({
  id: 'r1', site_id: 's1', title: 'November in search', fixed: true, kept_at: '2026-12-01T01:00:00Z', made_by: 'Sam', updated: '2026-12-01T01:00:00Z', links: 1,
  about: { measures: ['clicks', 'impressions', 'ctr', 'position'], type: 'web', range: '28', compare: 'previous', country: '', device: '', only: [], mark: true },
  sections: [{ kind: 'totals', heading: '', rows: 10, text: '' }, { kind: 'queries', heading: '', rows: 10, text: '' }],
  ...more,
})

const NOTE = `Clicks rose after the new guides went out.

Next month: the buying guide, and the gutter guard page.`

export function fillReports(api: MockApi) {
  fill(api)
  const all = ['web', 'web-ai'], named = ['web']
  const kind = (id: string, name: string, types = all, listed = false, change = false) => ({ id, name, types, listed, change })
  api.siteReports = {
    reports: [siteReport()],
    sections: [
      kind('totals', 'Headline figures'), kind('chart', 'Totals and chart'), kind('queries', 'Top queries', named, true), kind('pages', 'Top pages', all, true),
      kind('queries_up', 'Queries that rose', named, true, true), kind('queries_down', 'Queries that fell', named, true, true), kind('published', 'What was published'), kind('notes', 'Notes'),
    ],
    types: api.siteLinks.types, countries: api.siteLinks.countries,
  }
  const { site, home, measures, type, country, device, only, period, before, mark } = api.view!
  const chart = api.viewScreens.chart as SharedChart
  const part = (kind: string, draws: string, heading: string, answer: unknown, list = '', text = '') => ({ kind, draws, list, heading, text, answer })
  const queries = api.viewScreens.queries as SharedTable, pages = api.viewScreens.pages as SharedTable
  api.reportSeen = {
    title: 'November in search', site, home, measures, type, country, device, only, period, before, mark, brand: null, kept: '2026-12-01T01:00:00Z',
    sections: [
      part('totals', 'totals', 'Headline figures', { now: chart.now, before: chart.before, absent: false, notes: [] } satisfies SharedTotals),
      part('notes', 'notes', 'What happened', null, '', NOTE),
      part('chart', 'chart', 'Clicks and impressions', chart),
      part('queries', 'table', 'Top queries', { ...queries, rows: [...queries.rows, ...Array.from({ length: 17 }, (_, n) => ({ ...queries.rows[n % 3]!, name: `gutter question ${n + 1}` }))], page_size: 20 } satisfies SharedTable, 'queries'),
      part('pages', 'table', 'Top pages', { ...pages, total: 2, page_size: 10 } satisfies SharedTable, 'pages'),
      part('queries_down', 'table', 'Queries that fell', { rows: [], total: 0, page: 1, page_size: 10, absent: false, notes: [] } satisfies SharedTable, 'queries'),
      part('published', 'published', 'What was published', { rows: [{ title: 'How to look after your gutters', address: 'https://www.example.com/guides/gutters/', day: '2026-11-12', updated: false }, { title: '', address: 'https://www.example.com/shop/', day: '2026-11-09', updated: true }], total: 2, notes: ['Only what was sent to WordPress with OpenOptimize.'] } satisfies SharedPublished),
    ],
  } satisfies ReportSeen
}
