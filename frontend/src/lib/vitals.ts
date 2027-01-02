import type { Vitals, VitalsMetric, VitalsProblem, VitalsRating, VitalsState } from './types'

/** The three figures: what each is called, its name in full, what it says, and where good ends and poor begins. */
export const METRICS: Record<VitalsMetric, { name: string; full: string; says: string; good: number; poor: number }> = {
  lcp: { name: 'LCP', full: 'Largest Contentful Paint', says: 'How long until the main part of the page shows.', good: 2500, poor: 4000 },
  inp: { name: 'INP', full: 'Interaction to Next Paint', says: 'How long the page takes to answer a tap, click or key.', good: 200, poor: 500 },
  cls: { name: 'CLS', full: 'Cumulative Layout Shift', says: 'How much things jump about while the page is open.', good: 0.1, poor: 0.25 },
}
export const METRIC_KEYS = Object.keys(METRICS) as VitalsMetric[]

export const STATES: Record<VitalsState, [string, string]> = {
  passes: ['Passes', 'LCP, INP and CLS are all good for at least three in four visits. INP isn’t needed when Google has none.'],
  fails: ['Doesn’t pass', 'At least one of the three isn’t good.'],
  unsure: ['Not enough data', 'Google has some data, but not enough to assess LCP and CLS.'],
  none: ['No data', 'Google has no data, usually because too few people using Chrome visited. It doesn’t mean the page is slow or fast.'],
  unknown: ['Not checked yet', 'Google hasn’t answered for these yet.'],
}
export const STATE_KEYS = Object.keys(STATES) as VitalsState[]

export const RATINGS: Record<Exclude<VitalsRating, ''>, [string, string]> = { good: ['Good', 'bg-good'], improve: ['Needs improvement', 'bg-warn'], poor: ['Poor', 'bg-over'] }

export const PROBLEMS: Record<Exclude<VitalsProblem, ''>, string> = {
  key: 'Google refused this server’s key. Ask the person who runs this server to check it against the guide.',
  'api-off': 'The Chrome UX Report API is off in the key’s Google project. Ask the person who runs this server to turn it on.',
  quota: 'Google’s daily limit is reached. Checks continue automatically.',
  unreachable: 'Google isn’t answering. It is asked again tomorrow.',
}

/** A figure as Google writes it. Never rounded over a limit, or 2,504 ms would read as good. */
export function figure(metric: VitalsMetric, value: number | null): string {
  if (value === null) return '–'
  if (metric === 'inp') return `${value.toLocaleString('en-AU')} ms`
  if (metric === 'cls') return String(value)
  const short = Math.round(value / 100) / 10
  const { good, poor } = METRICS.lcp
  const crossed = [good, poor].some((limit) => value > limit !== short * 1000 > limit)
  return `${crossed ? value / 1000 : short} s`
}

/** The part of the whole, never shown as none or all when it isn't. */
export function part(value: number, of: number): string {
  if (of === 0) return '–'
  const n = (value / of) * 100
  if (n > 0 && n < 1) return 'under 1%'
  if (n > 99 && n < 100) return 'over 99%'
  return `${Math.round(n)}%`
}

export const isEmpty = (v: Vitals) => v.state === 'none' || v.state === 'unknown'
