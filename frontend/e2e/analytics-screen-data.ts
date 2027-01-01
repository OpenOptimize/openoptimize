import type { VisitRow, Visits, VisitScreen, VisitTable } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { day, fill as fillSearch, own, SCREEN as SEARCH } from './search-console-data.ts'

// The Analytics screen (decision 0143). Every figure is made up.

export const visits = (sessions: number, more: Partial<Visits> = {}): Visits => ({ sessions, new_people: Math.round(sessions * 0.7), engagement: sessions ? 0.62 : null, time: sessions ? 84 : null, key_events: Math.round(sessions / 12), revenue: sessions * 3, ...more })
export const visitRow = (name: string, now: number, was: number, more: Partial<VisitRow> = {}): VisitRow => ({ name, now: visits(now), before: visits(was, { engagement: was ? 0.55 : null }), address: '', page: null, ...more })
export const visitTable = (by: VisitTable['by'], rows: VisitRow[], more: Partial<VisitTable> = {}): VisitTable => ({ by, rows, total: rows.length, page: 1, page_size: 50, whole: rows.reduce((n, r) => n + (r.now.sessions ?? r.now.key_events ?? 0), 0), absent: false, refused: false, missing: 0, held_back: 0, rolled_up: 0, cost: 0.03, cost_paid: 0.005, ...more })
const event = (count: number): Visits => ({ sessions: null, new_people: null, engagement: null, time: null, key_events: count, revenue: null })

export const VISITS_SCREEN: VisitScreen = {
  search: { ...SEARCH.search },
  lists: ['channels', 'sources', 'ai', 'pages', 'countries', 'devices', 'events', 'dates'],
  measures: ['sessions', 'new_people', 'engagement', 'key_events', 'revenue'],
  currency: 'AUD', revenue_unknown: '',
  left_out: { short: 0, sampled: 0, held_back: 3, rolled_up: 0, nowhere: 12 },
  chart: {
    now: visits(2480, { key_events: 212.5, revenue: 7440.5 }), before: visits(2100, { engagement: 0.66, key_events: 180, revenue: 8000 }), absent: false,
    points: Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 ? null : visits(70 + ((n * 13) % 40), { key_events: 5 + (n % 6) }), before: visits(60 + ((n * 7) % 30), { key_events: 4 + (n % 4) }), before_start: day(n - 25), before_end: day(n - 25), part: false })),
    changing: [{ day: '2026-12-01', missing: false, ...visits(60) }, { day: '2026-12-02', missing: false, ...visits(22) }],
  },
}

export function fill(api: MockApi) {
  fillSearch(api)
  api.visits = structuredClone(VISITS_SCREEN)
  const guide = own(1)
  api.visitTables = {
    channels: visitTable('channels', [visitRow('Organic Search', 1400, 1100), visitRow('Direct', 600, 640), visitRow('AI Assistant', 90, 20), visitRow('Unassigned', 0, 4)]),
    sources: visitTable('sources', [visitRow('google / organic', 1350, 1090), visitRow('(direct) / (none)', 600, 640)]),
    ai: visitTable('ai', [visitRow('ChatGPT', 70, 15), visitRow('Perplexity', 20, 5)]),
    pages: visitTable('pages', [
      visitRow('www.example.com/guides/gutter-guide-1/', 480, 390, { address: guide.address, page: guide }),
      visitRow('www.example.com/shop/', 210, 260, { address: 'https://www.example.com/shop/' }),
    ], { total: 120 }),
    countries: visitTable('countries', [visitRow('AU', 1900, 1700), visitRow('', 12, 9)]),
    devices: visitTable('devices', [visitRow('mobile', 1500, 1200), visitRow('desktop', 900, 850)]),
    events: visitTable('events', [{ ...visitRow('request_quote', 0, 0), now: event(140), before: event(150) }, { ...visitRow('purchase', 0, 0), now: event(72.5), before: event(30) }]),
    dates: visitTable('dates', [visitRow(day(30), 90, 80), visitRow(day(29), 100, 70)]),
  }
  api.pageVisits = {
    period: SEARCH.search.period!, before_period: SEARCH.search.before, now: visits(480), before: visits(390), points: VISITS_SCREEN.chart!.points, measures: VISITS_SCREEN.measures, currency: 'AUD', absent: false,
    lacks: [],
    channels: [visitRow('Organic Search', 400, 300), visitRow('Direct', 80, 90)], sources: Array.from({ length: 12 }, (_, n) => visitRow(`source-${n + 1}.example / referral`, 20 - n, 4)), events: [{ ...visitRow('request_quote', 0, 0), now: event(40), before: event(20) }],
  }
}
