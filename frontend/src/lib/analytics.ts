// Google Analytics figures: what each is called, how it is written and what it counts (decision 0143).
import type { VisitMeasure, Visits } from './types'

type About = { label: string; why: string; color: string }
export const VISITS: Record<VisitMeasure, About> = {
  sessions: { label: 'Sessions', color: 'var(--brand)', why: 'Visits that began on one of this site’s pages.' },
  new_people: { label: 'New people', color: 'var(--foreground)', why: 'People on their first visit. Google can’t say how many people came over several days without counting some twice, so everyone else is only in Sessions.' },
  engagement: { label: 'Engagement', color: 'var(--good)', why: 'The share of visits that lasted over 10 seconds, saw two pages or had a key event.' },
  key_events: { label: 'Key events', color: 'var(--over)', why: 'What you marked as a key event in Google Analytics, in visits that began on these pages. Google can share one between visits, so it isn’t always a whole number.' },
  revenue: { label: 'Revenue', color: 'var(--result-link)', why: 'What visits that began on these pages brought in, as Google Analytics has it.' },
}

/** A figure as it is drawn: engagement in percent. */
export const visitValue = (n: Visits, m: VisitMeasure): number | null => (m === 'engagement' && n.engagement !== null ? n.engagement * 100 : n[m])

export function visitShown(value: number | null, m: VisitMeasure, currency = ''): string {
  if (value === null) return '–'
  if (m === 'engagement') return `${value.toFixed(1)}%`
  if (m !== 'revenue') return value.toLocaleString('en-AU', { maximumFractionDigits: 1 })
  // Whole amounts once the cents say nothing.
  const digits = Math.abs(value) < 1000 && !Number.isInteger(value) ? 2 : 0
  const money = /^[A-Z]{3}$/.test(currency) ? { style: 'currency' as const, currency } : {}
  return value.toLocaleString('en-AU', { ...money, minimumFractionDigits: digits, maximumFractionDigits: digits })
}

/** How a figure moved, or null when it didn't or can't be said. */
export function visitMoved(now: Visits, before: Visits, m: VisitMeasure, currency = ''): { by: string; better: boolean; was: string } | null {
  const [a, b] = [visitValue(now, m), visitValue(before, m)]
  if (a === null || b === null) return null
  const cents = m === 'revenue' ? 100 : 10
  const seen = (n: number) => Math.round(n * cents) / cents
  const by = seen(a) - seen(b)
  if (Math.abs(by) < 0.5 / cents) return null
  return { by: visitShown(Math.abs(by), m, currency), better: by > 0, was: visitShown(b, m, currency) }
}

/** "1m 24s". */
export const timeShown = (seconds: number | null) => {
  if (seconds === null) return '–'
  const whole = Math.round(seconds)
  return whole < 60 ? `${whole}s` : `${Math.floor(whole / 60)}m ${whole % 60}s`
}
