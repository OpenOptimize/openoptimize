// Days as `2026-11-30`, with no clock or time zone in them, and which of them figures can answer for.
import type { DateSearch, DayRange } from './types'

const DAY = 86_400_000
const at = (day: string) => Date.parse(`${day}T00:00:00Z`)
const iso = (time: number) => new Date(time).toISOString().slice(0, 10)

export const plusDays = (day: string, by: number) => iso(at(day) + by * DAY)
export const lengthOf = ({ start, end }: DayRange) => Math.round((at(end) - at(start)) / DAY) + 1
/** The first of the month so many months on. */
export const monthOf = (day: string, by = 0) => iso(Date.UTC(Number(day.slice(0, 4)), Number(day.slice(5, 7)) - 1 + by, 1))
/** The month's days in weeks from Monday, with a gap for those of other months. */
export function weeksOf(month: string): (string | null)[][] {
  const before = (new Date(at(month)).getUTCDay() + 6) % 7
  const days = lengthOf({ start: month, end: plusDays(monthOf(month, 1), -1) })
  const cells = [...Array<null>(before).fill(null), ...Array.from({ length: days }, (_, n) => plusDays(month, n))]
  while (cells.length % 7) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, n) => cells.slice(n * 7, n * 7 + 7))
}

export const spelled = ({ start, end }: DayRange) => `${start}_${end}`
/** Two days from `2026-11-03_2026-11-30`. Null for the name of a range. */
export function daysFrom(said: string): DayRange | null {
  const found = /^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})$/.exec(said)
  return found ? { start: found[1]!, end: found[2]! } : null
}

/** A year back is 364 days, so that weekdays meet, as the server counts it. */
const YEAR = 364
/** The days a comparison with a name would be, or null when not all of them are held. */
export function beside(range: DayRange, compare: string, first: string): DayRange | null {
  const back = compare === 'previous' ? lengthOf(range) : compare === 'last_year' ? YEAR : 0
  if (!back || plusDays(range.start, -back) < first) return null
  return { start: plusDays(range.start, -back), end: plusDays(range.end, -back) }
}

export const RANGES: Record<string, string> = {
  7: 'Last 7 days', 28: 'Last 28 days', 91: 'Last 3 months', 182: 'Last 6 months', 365: 'Last 12 months', 487: 'Last 16 months',
  this_month: 'This month', last_month: 'Last month', this_year: 'This year', all: 'All dates',
}
export const rangesOf = (search: DateSearch) => Object.keys(search.spans).filter((name) => RANGES[name])
/** Compared with as many days, so that a change in clicks is a gain or a loss. */
export const evenly = (search: Pick<DateSearch, 'period' | 'before'> | null | undefined) => !!search?.period && !!search.before && lengthOf(search.period) === lengthOf(search.before)
