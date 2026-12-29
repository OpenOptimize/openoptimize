// The draft beside the ranking pages. The scorer counts the draft and the brief holds the ranges:
// this only lines them up, and leaves out what an older brief never measured.
import type { Brief, Competitor, Result } from '@openoptimize/scorer'
import { originalOf, rangeText, type Original, type TargetId } from './targets'

export type MeasureId = 'words' | 'headings' | 'paragraphs' | 'images' | 'grade'
/** `max` is absent on a brief from before ranges, which asks for a least number of subheadings only. */
export type UsualRange = { min: number; max?: number }
export type Sits = 'below' | 'in' | 'above'
export type Measure = {
  id: MeasureId
  name: string
  /** Whether the content score checks it. The rest are a guide. */
  scored: boolean
  /** Null while the draft has nothing to measure. */
  yours: number | null
  /** Null when the brief holds no range for it. */
  range: UsualRange | null
  sits: Sits | null
  /** The target it answers to. None for the reading grade, which nobody can set. */
  target: TargetId | null
  /** What the ranking pages gave, when someone set their own target: null when they gave nothing. */
  original?: Original | null
}
/** The figures someone can set a target for, whether or not the brief has a range for them yet. */
type Options = { settable?: boolean }

const CHECKS = { headings: 'subheading_range', paragraphs: 'paragraph_range', images: 'image_range' } as const
const TARGETS = { words: 'words', headings: 'subheadings', paragraphs: 'paragraphs', images: 'images', grade: null } as const

/** A page's figure, or undefined where the brief never measured it. */
export function pageFigure(c: Competitor, id: MeasureId): number | undefined {
  if (id === 'words') return c.words
  if (id === 'headings') return c.subheadings
  if (id === 'grade') return c.reading?.sentences ? c.reading.grade : undefined
  return c[id]
}

export const pagesOf = (brief: Brief) => brief.competitors.filter((c) => !c.excluded)

function sitsIn(yours: number | null, range: UsualRange | null): Sits | null {
  if (yours === null || !range) return null
  return yours < range.min ? 'below' : range.max !== undefined && yours > range.max ? 'above' : 'in'
}

function checkRange(brief: Brief, id: keyof typeof CHECKS): UsualRange | null {
  for (const c of brief.checks) {
    if (c.kind === CHECKS[id]) return { min: c.min, max: c.max }
    if (id === 'headings' && c.kind === 'min_subheadings') return { min: c.min }
  }
  return null
}

/** One row for each figure the brief can say something about. */
export function measuresOf(brief: Brief, result: Result, { settable = false }: Options = {}): Measure[] {
  const pages = pagesOf(brief)
  const row = (id: MeasureId, name: string, yours: number | null, range: UsualRange | null, scored: boolean, original?: Original | null): Measure[] =>
    range || (settable && TARGETS[id]) || pages.some((c) => pageFigure(c, id) !== undefined)
      ? [{ id, name, scored, yours, range, sits: sitsIn(yours, range), target: TARGETS[id], ...(original !== undefined && { original }) }]
      : []
  const counted = (id: keyof typeof CHECKS, name: string, yours: number) => {
    const range = checkRange(brief, id)
    return row(id, name, yours, range, range !== null, originalOf(brief.checks.find((c) => c.kind === CHECKS[id])))
  }
  const { reading } = result
  const goal = brief.words?.goal
  // The grade's formula was fitted to English.
  const graded = Boolean(reading) && brief.locale.language.toLowerCase().split('-')[0] === 'en'
  return [
    // A goal is reached, not kept under: more words than it asks for is no miss.
    ...(goal ? row('words', 'Words', result.words, { min: goal }, false, { min: brief.words.min, max: brief.words.max }) : row('words', 'Words', result.words, brief.words, false)),
    ...counted('headings', 'Headings', result.subheadings),
    ...counted('paragraphs', 'Paragraphs', result.paragraphs),
    ...counted('images', 'Images', result.images),
    ...(graded ? row('grade', 'Reading grade', reading.sentences && reading.grade !== undefined ? Math.round(reading.grade) : null, brief.reading?.grade ?? null, false) : []),
  ]
}

export const usualText = rangeText

/** Where the draft sits, in words. A grade under the pages' is easier to read, which is no fault (decision 0092). */
export function sitsText(m: Measure): string {
  if (m.sits === null && m.yours === null) return 'Nothing to measure yet'
  // A grade needs three pages found for the main keyword. The other figures have no range when few pages have any.
  if (m.sits === null) return m.id === 'grade' ? 'Too few pages for a range' : 'No range from the pages'
  if (m.sits === 'in') return m.id === 'words' && m.original ? 'Goal reached' : 'In range'
  if (m.id === 'grade') return m.sits === 'below' ? 'Easier' : 'Harder'
  return m.sits === 'below' ? 'Below' : 'Above'
}

export function compareSummary(brief: Brief, result: Result): string {
  const ranged = measuresOf(brief, result).filter((m) => m.range)
  return `${ranged.filter((m) => m.sits === 'in').length} of ${ranged.length} in ${ranged.some((m) => m.original !== undefined) ? 'range' : 'the usual range'}`
}

export type PageSort = { by: 'rank' | 'score' | MeasureId; down: boolean }

/** The pages in the order asked for. A page without the figure comes last either way, and ties keep the brief's order:
 *  the main keyword's page before an "also cover" one at the same position. */
export function sortPages(pages: Competitor[], { by, down }: PageSort): Competitor[] {
  const of = (c: Competitor) => (by === 'rank' ? c.rank || undefined : by === 'score' ? (c.score ?? undefined) : pageFigure(c, by))
  return pages.map((c, at) => ({ c, at, n: of(c) })).sort((a, b) => {
    if (a.n === undefined || b.n === undefined) return Number(a.n === undefined) - Number(b.n === undefined) || a.at - b.at
    return (down ? b.n - a.n : a.n - b.n) || a.at - b.at
  }).map(({ c }) => c)
}
