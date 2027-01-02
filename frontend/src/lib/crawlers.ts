import { dayName, plural } from './sites'
import type { ByKind, CrawlerDates, CrawlerKind, DayRange, SiteSearch } from './types'

export const KINDS: { id: CrawlerKind; label: string; color: string; what: string }[] = [
  { id: 'search', label: 'Search', color: 'var(--brand)', what: 'Search engines finding pages to list' },
  { id: 'ai-answers', label: 'AI answers', color: 'var(--good)', what: 'AI tools finding or reading pages to answer people' },
  { id: 'ai-training', label: 'AI training', color: 'var(--over)', what: 'AI makers collecting pages to train models' },
  { id: 'seo', label: 'SEO tools', color: 'var(--foreground)', what: 'Tools that collect pages and links for their customers' },
  { id: 'preview', label: 'Previews', color: 'var(--warn)', what: 'Apps making the card shown with a shared link' },
  { id: 'other', label: 'Other', color: 'var(--muted-foreground)', what: 'Everything else that says it is a bot' },
]
export const kindName = (id: CrawlerKind) => KINDS.find((k) => k.id === id)?.label ?? id
/** The kinds a filter leaves, or all of them. `ai` is both of the AI kinds. */
export const kindsOf = (kind: string) => (kind === 'ai' ? KINDS.filter((k) => k.id.startsWith('ai-')) : kind ? KINDS.filter((k) => k.id === kind) : KINDS)
export const sumOf = (n: ByKind) => KINDS.reduce((sum, k) => sum + n[k.id], 0)

/** The date picker is Search Console's, and asks for all it says about itself. */
export const asSearch = (dates: CrawlerDates): SiteSearch => ({ ...dates, state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', missing: null, partial: false })

const ANSWERS: Record<number, string> = {
  200: 'OK', 204: 'No content', 206: 'Part of it', 301: 'Permanent redirect', 302: 'Temporary redirect', 303: 'See other (303)', 304: 'Not modified', 307: 'Temporary redirect', 308: 'Permanent redirect',
  400: 'Bad request', 401: 'Sign-in needed', 403: 'Forbidden', 404: 'Not found', 405: 'Not allowed this way', 406: 'Not acceptable', 408: 'Took too long', 410: 'Gone', 429: 'Too many requests', 451: 'Withheld for legal reasons',
  499: 'Crawler closed the connection', 500: 'Server error', 502: 'Bad gateway', 503: 'Unavailable', 504: 'Gateway took too long',
}
const CLASSES: Record<number, string> = { 1: 'Continuing', 2: 'OK', 3: 'Redirect', 4: 'Client error', 5: 'Server error' }
export const answerName = (status: number) => ANSWERS[status] ?? CLASSES[Math.floor(status / 100)] ?? ''

const DAY = 86_400_000
/** How far to trust the totals: when the log starts, the days nothing came in on, and when it all stopped. */
export function gaps({ empty, period, before, compare, first, last, newest }: CrawlerDates): string {
  const said: string[] = []
  const begins = first > period.start && first <= period.end
  if (begins) said.push(`The log starts on ${dayName(first, true)}.`)
  const holes = (dates: DayRange) => empty.filter((day) => day >= dates.start && day <= dates.end).length
  // The days before a log starts are missing from the dates compared with, too.
  const early = before && first > before.start ? Math.round((Date.parse(first) - Date.parse(before.start)) / DAY) : 0
  const now = holes(period), then = before ? holes(before) + early : 0
  if (now) said.push(`No log data for ${plural(now, 'day')} of these dates${then ? `, or for ${plural(then, 'day')} of the ones before` : ''}.`)
  else if (then) said.push(`No log data for ${plural(then, 'day')} of the dates before.`)
  // Why nothing is compared, unless these dates have nothing or the log's start says it already.
  const days = Math.round((Date.parse(period.end) - Date.parse(period.start)) / DAY) + 1
  if (!before && !begins && now < days) {
    if (!compare) said.push('The log doesn’t go back far enough to compare.')
    else if (compare !== 'none') said.push('No log data for the dates before, so there is nothing to compare with.')
  }
  // One day can be a log that is sent in the morning.
  if (Date.parse(last) - Date.parse(newest) > DAY) said.push(`The latest log data is for ${dayName(newest, true)}.`)
  return said.join(' ')
}

/** "3 Mar 2026, 14:05". Days are counted in UTC, so times are given in it too. */
export const momentName = (iso: string) => new Date(iso).toLocaleString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' })
