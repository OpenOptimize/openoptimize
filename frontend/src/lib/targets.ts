// The length and structure targets someone set in place of the ranking pages' own (decision 0097).
// They are in the brief, with what the pages gave kept beside them: this only reads them out.
import type { Brief, Check } from '@openoptimize/scorer'

export type TargetId = 'words' | 'subheadings' | 'paragraphs' | 'images'
export type Range = { min: number; max: number }
/** What to change. A target left out stays as it is, and null puts the ranking pages' own back. */
export type TargetChange = { words?: number | null } & Partial<Record<Exclude<TargetId, 'words'>, Range | null>>

type RangeCheck = Extract<Check, { kind: 'subheading_range' | 'paragraph_range' | 'image_range' }>
/** `max` is absent where an older brief asked for a least number only. */
export type Original = { min: number; max?: number }

const isRange = (c: Check): c is RangeCheck => c.kind === 'subheading_range' || c.kind === 'paragraph_range' || c.kind === 'image_range'

/** What the ranking pages gave for a check someone changed: null when they gave nothing, undefined when it is unchanged. */
export const originalOf = (c: Check | undefined): Original | null | undefined => (c && isRange(c) ? c.original : undefined)

export const rangesSet = (brief: Brief): boolean => brief.checks.some((c) => originalOf(c) !== undefined)

/** "by you" is only true for those who can change the brief. Anyone else is told it was set, not that they did it. */
export const setBy = (canChange: boolean) => (canChange ? 'Set by you' : 'Set for this brief')

const figure = (n: number) => n.toLocaleString('en-AU')

export function rangeText({ min, max }: Original): string {
  if (max === undefined) return `${figure(min)} or more`
  if (min === max) return figure(min)
  return min <= 0 ? `Up to ${figure(max)}` : `${figure(min)} to ${figure(max)}`
}

/** The ranking pages' own, to show beside a changed target. */
export const originalText = (original: Original | null) => (original ? `Ranking pages: ${rangeText(original).replace(/^Up/, 'up')}` : 'The ranking pages gave no range')
