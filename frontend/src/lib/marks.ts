// Where each mark falls on a chart. A chart's points are days or weeks with gaps between them, so a
// mark is placed by its dates and never by counting days from the first point (decision 0170).
import type { DayRange, Mark, MarkKind } from './types'

export const MARK_KINDS: { kind: MarkKind; label: string }[] = [
  { kind: 'note', label: 'Notes' },
  { kind: 'send', label: 'Sent from this app' },
  { kind: 'update', label: 'Google updates' },
  { kind: 'page', label: 'Page changes' },
  { kind: 'test', label: 'SEO tests' },
  { kind: 'move', label: 'Moved pages' },
]

/** Off until someone turns them on: a site's pages change most weeks. */
export const QUIET: MarkKind[] = ['page']

export type Placed = { mark: Mark; from: number; to: number }

/** The marks that touch these points, and the first and last point each covers. */
export function placeMarks(marks: Mark[], points: DayRange[]): Placed[] {
  return marks.flatMap((mark) => {
    const from = points.findIndex((p) => p.end >= mark.start)
    // Without an end it is still going on.
    const to = points.findLastIndex((p) => mark.end === null || p.start <= mark.end)
    return from < 0 || to < from ? [] : [{ mark, from, to }]
  })
}

export type Glyph = { n: number; kind: MarkKind; row: number; count: number }

/** What to draw along the foot of the chart. Marks of a kind too close to tell apart share one shape. */
export function glyphs(placed: Placed[], step: number, size = 9): Glyph[] {
  const found: Glyph[] = []
  const rows = MARK_KINDS.filter(({ kind }) => placed.some((p) => p.mark.kind === kind))
  rows.forEach(({ kind }, row) => {
    const at = placed.filter((p) => p.mark.kind === kind).map((p) => p.from).sort((a, b) => a - b)
    let last: Glyph | null = null
    for (const n of at) {
      if (last && (n - last.n) * step < size) last.count++
      else found.push((last = { n, kind, row, count: 1 }))
    }
  })
  return found
}

/** What to say at a point: what covers it, and what begins too close beside it to be pointed at alone. */
export function marksAt(placed: Placed[], n: number, step: number, reach = 5): Mark[] {
  const near = step > 0 ? Math.floor(reach / step) : 0
  return placed.filter((p) => (n >= p.from && n <= p.to) || Math.abs(p.from - n) <= near).map((p) => p.mark)
}

/** Today as Google counts it, in California. Its figures for a day are for that day there. */
export const googleToday = (now = new Date()) => googleDay(now)
/** The day Google counts a moment in, so a list and the marks on a chart give the same day. */
export const googleDay = (at: Date | string) => new Date(at).toLocaleDateString('en-CA', { timeZone: 'America/Los_Angeles' })
