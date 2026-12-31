// What every part of a shared view is given. See docs/decisions/0232.
import type { Numbers, SharedView, SomeNumbers } from '@/lib/types'

export type Part = {
  view: SharedView
  /** Its id, which is also its address under the link's. */
  id: string
  /** The link's own address on the server. */
  from: string
  /** The dates a visitor chose, if they may. */
  dates: string
}

/** A figure the link doesn't show never arrives, and what isn't in `measures` is never drawn. */
export const whole = <T extends SomeNumbers | null>(n: T): T extends null ? null : Numbers => (n && { clicks: 0, impressions: 0, ctr: null, position: null, ...n }) as T extends null ? null : Numbers
