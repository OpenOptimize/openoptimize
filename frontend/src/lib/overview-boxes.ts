// The boxes of a site's Overview, and each person's choice of which show and in what order
// (docs/decisions/0226). A new box needs a line here and its part in the screen.
import type { OverviewBox } from './types'

export type BoxName = 'performance' | 'each-figure' | 'work' | 'queries' | 'gaining' | 'losing'
export const BOXES: { name: BoxName; title: string; about?: string; shown: boolean }[] = [
  { name: 'performance', title: 'Performance', about: 'Everything on one chart', shown: true },
  { name: 'each-figure', title: 'A chart for each figure', about: 'Clicks, impressions, CTR and position', shown: false },
  { name: 'work', title: 'Pages to work on', shown: true },
  { name: 'queries', title: 'Top queries', shown: true },
  { name: 'gaining', title: 'Gaining clicks', shown: true },
  { name: 'losing', title: 'Losing clicks', shown: true },
]

export type Arranged = { name: BoxName; shown: boolean }
export const USUAL: Arranged[] = BOXES.map(({ name, shown }) => ({ name, shown }))

/** What someone chose, less any box that is gone. One added since comes after the box it usually follows. */
export function arranged(chosen: OverviewBox[]): Arranged[] {
  const own = chosen.flatMap(({ name, shown }) => (USUAL.some((b) => b.name === name) ? [{ name: name as BoxName, shown }] : []))
  if (!own.length) return USUAL
  USUAL.forEach((box, n) => {
    if (own.some((b) => b.name === box.name)) return
    const after = own.findIndex((b) => b.name === USUAL[n - 1]?.name)
    own.splice(after + 1, 0, box)
  })
  return own
}

export function moveBox(boxes: Arranged[], from: number, by: -1 | 1): Arranged[] {
  const to = from + by
  if (to < 0 || to >= boxes.length) return boxes
  const next = [...boxes]
  ;[next[from], next[to]] = [next[to]!, next[from]!]
  return next
}

export const same = (a: Arranged[], b: Arranged[]) => a.length === b.length && a.every((box, n) => box.name === b[n]!.name && box.shown === b[n]!.shown)
