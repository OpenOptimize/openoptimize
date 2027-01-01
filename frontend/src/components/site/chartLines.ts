// The lines a chart over time can draw, wherever their figures come from (docs/decisions/0226). Each
// brings its own scale, so clicks from one source can stand beside visits from another.
import type { PictureFigure, PictureLine, Tone } from '@/lib/picture'
import { count, MEASURES, moved, shown, valueOf, type Measure } from '@/lib/sites'
import type { ChartPoint, Numbers } from '@/lib/types'
import { roundUp, scaleOf } from './LineChart'

export const GOOGLE_SEARCH = 'Google Search Console'
export type ChartLine = PictureLine & {
  key: string
  /** Where the figures come from, which is said wherever a chart has more than one source. */
  source: string
  /** The figure for all the dates, and its name where there is room. */
  figure: PictureFigure
  total: string
  show: (n: number | null) => string
}

const TONES: Tone[] = ['brand', 'foreground', 'good', 'over']
const OF: Record<Measure, Tone> = { clicks: 'brand', impressions: 'foreground', ctr: 'good', position: 'over' }
const TOTAL: Record<Measure, string> = { clicks: 'Total clicks', impressions: 'Total impressions', ctr: 'Average CTR', position: 'Average position' }
/** More would need colors nobody could tell apart. */
export const MOST = TONES.length

export function searchLine(m: Measure, now: Numbers, before: Numbers | null, points: ChartPoint[], uneven: boolean, source = GOOGLE_SEARCH): ChartLine {
  const values = points.map((p) => p.now && valueOf(p.now, m))
  const was = points.map((p) => p.before && valueOf(p.before, m))
  const { low, high } = scaleOf([...values, ...was].filter((v): v is number => v !== null), m)
  const change = before && moved(now, before, m)
  const down = m === 'position'
  return {
    key: m, source, name: MEASURES[m], total: TOTAL[m], tone: OF[m], values, before: was,
    top: down ? low : high, bottom: down ? high : low,
    tick: (n) => (m === 'ctr' ? `${n}%` : count(n)),
    show: (n) => shown(n, m),
    figure: {
      name: MEASURES[m], value: shown(valueOf(now, m), m), tone: OF[m],
      // More days is not a gain, though a better position still is.
      change: change ? { by: change.by, up: change.better, better: uneven && (m === 'clicks' || m === 'impressions') ? null : change.better, was: change.was } : null,
    },
  }
}

type Counted = { start: string; now: number | null; before: number | null }
/** Something counted by another source, such as visits. It is placed by date on the points of the chart
 * it joins, so its points must be as many days each: weeks where the chart has weeks. A point that
 * source has nothing for is a gap, never zero. */
export function countLine({ key, source, name, tone, now, before, points }: { key: string; source: string; name: string; tone: Tone; now: number | null; before: number | null; points: Counted[] }, along: { start: string }[], uneven: boolean): ChartLine {
  const at = new Map(points.map((p) => [p.start, p]))
  const values = along.map((p) => at.get(p.start)?.now ?? null)
  const was = along.map((p) => at.get(p.start)?.before ?? null)
  const by = now === null || before === null ? 0 : now - before
  const said = (n: number | null) => (n === null ? '–' : count(n))
  return {
    key, source, name, total: name, tone, values, before: was, bottom: 0,
    top: roundUp(Math.max(1, ...[...values, ...was].filter((v): v is number => v !== null))),
    tick: count, show: said,
    figure: { name, value: said(now), tone, change: by ? { by: count(Math.abs(by)), up: by > 0, better: uneven ? null : by > 0, was: count(before!) } : null },
  }
}

/** No two lines drawn together share a color: the first keeps its own, and a later one takes one that is free. */
export function apart(lines: ChartLine[]): ChartLine[] {
  const used = new Set<Tone>()
  return lines.map((line) => {
    const tone = used.has(line.tone) ? TONES.find((t) => !used.has(t) && !lines.some((l) => l.tone === t)) ?? line.tone : line.tone
    used.add(tone)
    return tone === line.tone ? line : { ...line, tone, figure: { ...line.figure, tone } }
  })
}
