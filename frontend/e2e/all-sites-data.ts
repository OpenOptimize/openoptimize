import type { AllSites, MovedPage, Site, SiteFigures } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { day, numbers } from './search-console-data.ts'

// Made-up sites, each in a state All sites has to show (decision 0220).

const wave = (clicks: number, slope: number) => Array.from({ length: 28 }, (_, n) => Math.max(0, Math.round((clicks / 28) * (1 + slope * (n / 27 - 0.5) + 0.25 * Math.sin(n * 0.9)))))
export const figures = (id: string, clicks: number, was: number, more: Partial<SiteFigures> = {}): SiteFigures => ({
  id, state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', first: '2025-08-01', last: day(30),
  now: numbers(clicks, clicks * 34, 8.4), before: numbers(was, was * 36, 9.1), unfair: '', partial: false,
  clicks: wave(clicks, clicks > was ? 0.4 : -0.6), clicks_before: wave(was, 0), ...more,
})
const none = { now: null, before: null, clicks: [], clicks_before: [] }
export const NAMES: [string, string, SiteFigures | null][] = [
  ['s1', 'Harbor Gutters', figures('s1', 4210, 4020)],
  ['s2', 'Summit Roofing and Restoration of Greater Springfield', figures('s2', 1830, 2960)],
  ['s3', 'Maple Dental', figures('s3', 12480, 12455)],
  ['s4', 'Brightside Tutors', figures('s4', 640, 0, { before: null, unfair: 'started', first: day(9), partial: true, clicks_before: [] })],
  ['s5', 'Old Mill Bakery', figures('s5', 310, 0, { before: null, unfair: 'stopped', last: day(18), partial: true, clicks: wave(310, 0).map((c, n) => (n > 15 ? null : c)), clicks_before: [], problem: 'Google no longer lets this connection read the property.' })],
  ['s6', 'Lakeview Vets', { ...figures('s6', 0, 0), ...none, state: 'importing', importing: true, days_done: 120, days_total: 480, first: null, last: null }],
  ['s7', 'Corner Books', null],
  ['s8', 'Pine Street Yoga', figures('s8', 96, 118)],
]
export function fill(api: MockApi) {
  const [first] = api.sites as [Site]
  api.sites = NAMES.map(([id, name], n) => ({ ...first, id, name, home: `https://${name.toLowerCase().replace(/[^a-z]+/g, '-').slice(0, 24)}.example/`, is_default: n === 0 }))
  const period = { start: day(3), end: day(30) }, before = { start: '2026-10-06', end: day(2) }
  api.allSites = {
    dates: { range: '28', compare: 'previous', spans: { 7: { start: day(24), end: day(30) }, 28: period, all: { start: '2025-08-01', end: day(30) } }, first: '2025-08-01', last: day(30), period, before, step: 1 },
    sites: NAMES.flatMap(([, , f]) => (f ? [f] : [])), choices: [], groups: [], counting: false,
    total: null, moves: [],
  } satisfies AllSites
}
/** A group of four of them, one part of another and one still importing. */
export function fillGroup(api: MockApi) {
  const now = figures('', 6040, 0).clicks, before = wave(6980, 0)
  api.allSites.groups = [{ id: 'g1', name: 'Home services', shared: true, can_change: true, mine: true, sites: ['s1', 's2', 's8', 's6'] }]
  api.allSites.total = {
    now: numbers(6040, 205360, 8.4), before: numbers(6980, 251280, 9.1), partial: false, counted: ['s1', 's2'],
    points: now.map((clicks, n) => ({ start: day(n + 3), end: day(n + 3), now: numbers(clicks!, clicks! * 34, 8.4), before: numbers(before[n]!, before[n]! * 36, 9.1), before_start: before28(n), before_end: before28(n), part: false })),
    left: [{ site_id: 's8', why: 'inside', by: ['s1'] }, { site_id: 's6', why: 'waiting', by: [] }],
  }
}
const before28 = (n: number) => new Date(Date.UTC(2026, 9, 6 + n)).toISOString().slice(0, 10)
/** Two sites held up by the same thing, three that fell, and one that only fell as last year. */
export function fillAttention(api: MockApi) {
  const dates = { period: { start: day(3), end: day(30) }, against: { start: '2026-10-06', end: day(2) } }
  const n = (clicks: number, impressions: number, position: number) => ({ clicks, impressions, ctr: clicks / impressions, position })
  api.attention = {
    problems: [{ said: 'Google no longer accepts the connection, so no new data is imported. Press Reconnect in Settings → Integrations.', sites: ['s5', 's6'] }],
    falls: [
      { site_id: 's2', ...dates, now: n(1830, 62220, 11.2), before: n(2960, 106560, 9.1), lost: 1130, beyond: 1130, last_year: null, cause: 'shown', last: day(30), page: { address: 'https://summit-roofing-and-resto.example/roof-repair-after-storms', clicks: 420 } },
      { site_id: 's1', ...dates, now: n(4210, 210500, 8.4), before: n(5400, 200000, 8.3), lost: 1190, beyond: 800, last_year: 7, cause: 'clicked', last: day(30), page: null },
      { site_id: 's8', ...dates, now: n(60, 2900, 14), before: n(118, 4100, 12.4), lost: 58, beyond: 58, last_year: null, cause: 'both', last: day(30), page: null },
    ],
    seasonal: ['s3'],
  }
}

/** Searches that fell across three sites, and one that two of them compete for. */
export function fillAcross(api: MockApi) {
  const of = (site_id: string, now: number, before: number, position = 8.4) => ({ site_id, now: numbers(now, now * 30, position), before: numbers(before, before * 30, 9.1) })
  api.across = {
    dates: api.allSites.dates, groups: [{ id: 'g1', name: 'Home services', shared: true, can_change: true, mine: true, sites: ['s1', 's2', 's8'] }],
    moved: [
      { name: 'gutter cleaning near me', now: 410, before: 760, sites: [of('s2', 90, 420), of('s1', 300, 330), of('s8', 20, 10)] },
      { name: 'emergency roof repair after a storm in greater springfield', now: 120, before: 205, sites: [of('s2', 120, 205)] },
    ],
    shared: [{ name: 'roof inspection', country: 'usa', short: 'US', clicks: 64, impressions: 1920, sites: [of('s2', 40, 0, 6.2), of('s1', 24, 0, 11.8)] }],
    page: 1, size: 50, total: 2, counted: ['s1', 's2', 's8'], left: [{ site_id: 's4', why: 'started', by: [] }], even: true, top: 3, partial: false, counting: false,
  }
}

/** One site that took over from another eight weeks into the chart, with pages in every state. */
export function fillMove(api: MockApi) {
  const page = (path: string, to: string | null, more: Partial<MovedPage>): MovedPage => ({ old: [`${home('s5')}${path}`], more: 0, to: to === null ? null : `${home('s1')}${to}`, by: to === null ? '' : 'redirect', state: 'across', before: 0, now_old: 0, now_new: 0, ...more })
  const home = (id: string) => api.sites.find((s) => s.id === id)!.home
  const points = Array.from({ length: 84 }, (_, n) => {
    const before = n < 56
    const old = before ? 60 + (n % 7) * 4 : n < 80 ? Math.max(0, 40 - (n - 56) * 4) : null
    const next = before ? null : 10 + (n - 56) * 2
    return { start: plus(n), end: plus(n), old, new: next, total: (old ?? 0) + (next ?? 0), part: n >= 80 }
  })
  api.allSites.moves = [{ id: 'm1', old: 's5', new: 's1', moved_on: plus(56) }]
  api.move = {
    move: api.allSites.moves[0]!, now: { start: plus(56), end: plus(83) }, before: { start: plus(28), end: plus(55) },
    clicks_before: 2016, clicks_old: 220, clicks_new: 1036, partial: true, last_year: -6, points,
    counts: { across: 38, missing: 3, home: 1, unseen: 2 }, clicks: { across: 1612, missing: 260, home: 84, unseen: 60 },
    pages: [
      page('sourdough-starter-guide-for-complete-beginners', null, { state: 'missing', before: 210 }),
      page('menu', '', { state: 'home', before: 84, now_old: 3, now_new: null }),
      page('catering', 'catering', { state: 'unseen', by: 'address', before: 48, now_old: 6 }),
      page('', '', { by: 'address', before: 640, now_old: 20, now_new: 580 }),
      page('visit', 'visit-us', { old: [`${home('s5')}visit`, `${home('s5')}visit?from=map`, `${home('s5')}find-us`], more: 2, before: 320, now_old: 0, now_new: 344 }),
    ],
    page: 1, size: 50, total: 5, unread: 2, waiting: [], shared: false, counting: false, also: [],
    split: [],
  }
}
const plus = (n: number) => new Date(Date.UTC(2026, 7, 10 + n)).toISOString().slice(0, 10)
