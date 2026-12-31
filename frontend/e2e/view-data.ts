import type { SharedChart, SharedTable, SiteLink } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill as fillFigures, numbers, SCREEN } from './search-console-data.ts'

// A link to a site's figures (decision 0232). Every figure is made up.

const rows = (names: [string, string][]): SharedTable => ({
  rows: names.map(([name, title], n) => ({ name, title, now: numbers(60 - n * 9, 1900 - n * 210, 2.1 + n), before: numbers(48 - n * 6, 1700 - n * 190, 2.9 + n) })),
  total: 120, page: 1, page_size: 50, absent: false, notes: [],
})

export const siteLink = (more: Partial<SiteLink> = {}): SiteLink => ({
  id: 'v1', token: 'view-token', name: 'Kim at Example', site_id: 's1', site: 'Example', has_password: false, ends: null, made_by: 'Sam', created: '2026-12-19T01:00:00Z', revoked: null, last_used: '2026-12-20T01:00:00Z',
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
    locked: false, site: 'Example', home: 'https://www.example.com/', measures: ['clicks', 'impressions', 'ctr', 'position'], type: 'web', country: '', device: '', only: [], period, before, dates: null, mark: true,
    screens: [{ id: 'chart', name: 'Totals and chart', kind: 'chart' }, { id: 'queries', name: 'Queries', kind: 'table' }, { id: 'pages', name: 'Pages', kind: 'table' }],
  }
  const chart = SCREEN.chart!
  api.viewScreens = {
    chart: { now: chart.now, before: chart.before, points: chart.points.map((p) => ({ ...p, part_before: false })), changing: [{ day: '2026-12-01', now: numbers(2, 60, 5) }], absent: false, notes: ['12 Nov 2026 is missing, so figures can be too low.'] } as SharedChart,
    queries: { ...rows([['gutter cleaning', ''], ['how to clean gutters without a ladder', ''], ['gutter guard', '']]), notes: ['Google leaves rare searches out, so these rows add up to less than the site’s total.'] },
    pages: rows([['https://www.example.com/guides/gutters/', 'How to look after your gutters'], ['https://www.example.com/shop/', '']]),
  }
}
