import { count, plural } from './sites'
import type { IndexChecking, IndexNeed, IndexProblem, IndexStatus } from './types'

export const STATUS: Record<IndexStatus, string> = { indexed: 'Indexed', 'not-indexed': 'Not indexed', unknown: 'Not known yet' }

/** Google's fixed names, as a person says them. One added later is shown with its underscores taken out. */
const NAMES: Record<string, string> = {
  ALLOWED: 'Allowed', DISALLOWED: 'Blocked by robots.txt',
  INDEXING_ALLOWED: 'Allowed', BLOCKED_BY_META_TAG: 'Blocked by a noindex tag', BLOCKED_BY_HTTP_HEADER: 'Blocked by a noindex header', BLOCKED_BY_ROBOTS_TXT: 'Blocked by robots.txt',
  SUCCESSFUL: 'Worked', SOFT_404: 'Looked like a “not found” page', BLOCKED_ROBOTS_TXT: 'Blocked by robots.txt', NOT_FOUND: 'Not found (404)', ACCESS_DENIED: 'Asked for a sign-in (401)',
  SERVER_ERROR: 'Server error (5xx)', REDIRECT_ERROR: 'Redirect error', ACCESS_FORBIDDEN: 'Turned away (403)', BLOCKED_4XX: 'Refused (4xx)', INTERNAL_CRAWL_ERROR: 'Google had an error', INVALID_URL: 'Bad address',
  MOBILE: 'As a phone', DESKTOP: 'As a computer', PASS: 'Valid', PARTIAL: 'Valid with warnings', FAIL: 'Has errors', NEUTRAL: 'None found',
}
export const named = (name: string) => NAMES[name] ?? (name.charAt(0) + name.slice(1).toLowerCase()).replaceAll('_', ' ')

export const PROBLEMS: Record<Exclude<IndexProblem, ''>, string> = {
  connect: 'Google isn’t connected, so pages can’t be checked. Connect it again in Settings → Integrations.',
  reconnect: 'Google no longer accepts the connection. Press Reconnect in Settings → Integrations.',
  keys: 'Google refused this install’s keys. Whoever runs it has to check them against the Search Console guide.',
  'api-off': 'The Search Console API is off in this install’s Google project. Whoever runs it has to turn it on.',
  'no-access': 'The connected Google account can’t check pages in this property. It needs full access in Search Console.',
  quota: 'Google says its limit is used up for now. Checking goes on by itself.',
  unreachable: 'Google isn’t answering. Checking goes on by itself.',
}

/** What wants looking at, and what each means. */
export const NEEDS: Record<IndexNeed, [string, string]> = {
  dropped: ['Dropped out of the index', 'Google had these pages in its index and no longer does. Open one to see when that was noticed and the reason.'],
  'new-out': ['New and still not indexed', 'Found more than 14 days ago, and less than 90, and not in the index yet. Pages found on the day the site was added aren’t counted, as we can’t tell when they were made. Those from a sitemap added later are.'],
  'sitemap-out': ['In the sitemap, not indexed', 'Your sitemap asks for these to be found, but Google doesn’t have them. Fix what keeps them out, or take them out of the sitemap.'],
  'other-address': ['Google picked another address', 'Google shows a different address from the one the page names as its main one. Pages that name that address themselves aren’t counted.'],
  'clicks-no-sitemap': ['Clicks, but not in the sitemap', 'People reach these from search, but your sitemap leaves them out. Clicks are the last 28 days with figures.'],
  stale: ['Not crawled for 90 days', 'When last checked, Google hadn’t read these for 90 days, so it hadn’t seen anything changed since. Links from your other pages help it come back.'],
}

/** How long going through every page takes, or why it can't be said. */
export function roundOf(c: IndexChecking): string {
  const inside = c.pages - c.outside
  if (inside <= 0) return ''
  if (c.round_days === null) return 'Every check Google allows today goes to other sites.'
  if (c.round_days <= 1) return `All ${plural(inside, 'page')} can be checked in a day.`
  return `Checking all ${plural(inside, 'page')} takes about ${plural(c.round_days, 'day')}.`
}

/** How the round was worked out, for its tooltip. */
export const roundWhy = (c: IndexChecking) =>
  `Google allows ${count(c.properties[0]?.limit ?? 2000)} checks a day for each Search Console property, shared by every site that uses it. 200 of them are kept for Check now. Pages with clicks and new pages go first.`

/** Checks left today for a property's pages. */
export const leftFor = (c: IndexChecking, site_url: string) => c.properties.filter((p) => p.site_url === site_url).reduce((n, p) => n + Math.max(0, p.limit - p.used), 0)

/** Checks left for the chosen pages' properties, the one with the fewest first to run out, and whether they all fit. */
export function leftToday(c: IndexChecking, chosen: string[]): { left: number; fits: boolean } {
  const urls = [...new Set(chosen)]
  const left = urls.map((u) => leftFor(c, u))
  return { left: Math.min(...left), fits: urls.every((u, n) => chosen.filter((x) => x === u).length <= left[n]!) }
}
