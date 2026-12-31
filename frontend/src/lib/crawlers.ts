import type { ByKind, CrawlerDates, CrawlerKind, SiteSearch } from './types'

export const KINDS: { id: CrawlerKind; label: string; color: string; what: string }[] = [
  { id: 'search', label: 'Search', color: 'var(--brand)', what: 'Search engines finding pages to list' },
  { id: 'ai-answers', label: 'AI answers', color: 'var(--good)', what: 'AI tools finding or reading pages to answer people' },
  { id: 'ai-training', label: 'AI training', color: 'var(--over)', what: 'AI makers collecting pages to train models' },
  { id: 'seo', label: 'SEO tools', color: 'var(--foreground)', what: 'Tools that collect pages and links for their customers' },
  { id: 'preview', label: 'Previews', color: 'var(--warn)', what: 'Apps making the card shown with a shared link' },
  { id: 'other', label: 'Other', color: 'var(--muted-foreground)', what: 'Everything else that says it is a bot' },
]
export const kindName = (id: CrawlerKind) => KINDS.find((k) => k.id === id)?.label ?? id
export const sumOf = (n: ByKind) => KINDS.reduce((sum, k) => sum + n[k.id], 0)

/** The date picker is Search Console's, and asks for all it says about itself. */
export const asSearch = (dates: CrawlerDates): SiteSearch => ({ ...dates, state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', missing: null, partial: false })

const ANSWERS: Record<number, string> = {
  200: 'OK', 204: 'No content', 206: 'Part of it', 301: 'Moved for good', 302: 'Moved for now', 303: 'See another page', 304: 'Not changed', 307: 'Moved for now', 308: 'Moved for good',
  400: 'Bad request', 401: 'Sign-in needed', 403: 'Not allowed', 404: 'Not found', 405: 'Not allowed this way', 406: 'Not acceptable', 408: 'Took too long', 410: 'Gone', 429: 'Too many requests', 451: 'Withheld for legal reasons',
  499: 'Crawler hung up', 500: 'Server error', 502: 'Bad gateway', 503: 'Unavailable', 504: 'Gateway took too long',
}
const CLASSES: Record<number, string> = { 1: 'Continuing', 2: 'OK', 3: 'Sent elsewhere', 4: 'Refused or missing', 5: 'Server error' }
export const answerName = (status: number) => ANSWERS[status] ?? CLASSES[Math.floor(status / 100)] ?? ''

/** "3 Mar 2026, 14:05". Days are counted in UTC, so times are given in it too. */
export const momentName = (iso: string) => new Date(iso).toLocaleString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' })
