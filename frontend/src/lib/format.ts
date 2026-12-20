import { BREAK, tokenize } from '@openoptimize/scorer'
const rtf = new Intl.RelativeTimeFormat('en-AU', { numeric: 'auto' })
const day = new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'short' })
const dayYear = new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })

/** "5 minutes ago", "yesterday", then a date once it is more than a week old. */
export function ago(iso: string | null, now: number = Date.now()): string {
  if (!iso) return 'Never'
  const then = new Date(iso).getTime()
  const seconds = Math.round((then - now) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 45) return 'Just now'
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(seconds / 3600), 'hour')
  if (abs < 7 * 86400) return rtf.format(Math.round(seconds / 86400), 'day')
  return shortDate(iso, now)
}

export function shortDate(iso: string, now: number = Date.now()): string {
  const date = new Date(iso)
  return date.getFullYear() === new Date(now).getFullYear() ? day.format(date) : dayYear.format(date)
}

export const pct = (n: number) => `${Math.round(n * 100)}%`
export const pts = (n: number) => (n >= 0.95 ? `+${Math.round(n)}` : `+${n.toFixed(1)}`)
export const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('') || '?'

const times = (n: number) => (n === 1 ? 'time' : 'times')
/** One plain sentence for a term chip: the target range, then where the draft stands. */
export function termHint(t: { min: number; max: number; count: number }): string {
  const range = t.min === t.max ? `${t.min}` : `${t.min}–${t.max}`
  const now = t.count === 0 ? 'Not used yet.' : `Currently used ${t.count} ${times(t.count)}.`
  return `Use ${range} ${times(t.max)}. ${now}`
}

/** The scorer's key for a text: texts with the same key count the same uses,
 *  and the builder merges terms by it (builder 0.7.1). */
export const scorerKey = (text: string) => tokenize(text).filter((x) => x !== BREAK).join(' ')

/** The texts you added that ended up in this term. An added term can merge with
 *  another that the scorer counts as the same, and take its name, so match on
 *  the scorer's key for the name and every variant. */
export function addedIn(term: { term: string; variants: string[] }, added: string[]): string[] {
  const keys = new Set([term.term, ...term.variants].map(scorerKey))
  return added.filter((a) => keys.has(scorerKey(a)))
}

/** Your added texts with this term's removed: what "Remove added term" sends. */
export function withoutAdded(term: { term: string; variants: string[] }, added: string[]): string[] {
  const mine = new Set(addedIn(term, added))
  return added.filter((a) => !mine.has(a))
}

/** US dollars, plainly. Under a dollar shows tenths of a cent, so a search is never shown as costing nothing. */
export function usd(n: number): string {
  const value = Math.abs(n)
  const shown = value.toLocaleString('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: value >= 1 || value === 0 ? 2 : 3 })
  return `${n < 0 ? '-' : ''}US$${shown}`
}

/** "2026-12" as "December 2026". */
export function monthName(month: string): string {
  const [year, number] = month.split('-').map(Number)
  return new Date(Date.UTC(year, number - 1, 1)).toLocaleDateString('en-AU', { month: 'long', year: 'numeric', timeZone: 'UTC' })
}
