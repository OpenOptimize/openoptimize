// What the Bing screens in Settings share (decision 0180).
import { ApiError } from '@/lib/api'
import type { BingDays } from '@/lib/types'

export const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
export const number = (n: number) => n.toLocaleString('en-US')
export const days = (n: number) => (n === 1 ? '1 day' : `${number(n)} days`)
/** A day as Bing names it, which has no time or zone to shift it. */
export const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
export const on = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
export const span = (t: BingDays) => (t.days === 1 ? `1 day, ${day(t.first)}` : `${number(t.days)} days, from ${day(t.first)} to ${day(t.last)}`)

export const PROBLEMS = {
  refused: 'Bing refused one of the keys. Remove it in Settings → Integrations and add a new one.',
  unreachable: "Bing didn't answer for one of the keys, so some sites may be missing. Try again in a minute.",
}
