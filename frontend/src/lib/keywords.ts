import type { Brief, Term } from '@openoptimize/scorer'
import { addedIn } from './format'

/** A keyword the page targets: the brief's own, or one it was asked to also cover. */
export type TargetKeyword = {
  keyword: string
  main: boolean
  /** The brief term the builder made for it, which the scorer counts. Absent when it was left out, or a long keyword was kept only in parts. */
  term: Term | null
  /** Left out by a person, so not scored. */
  off: boolean
  /** Pages read from this keyword's own search. */
  pages: number
}

/**
 * The main keyword, then each "also cover" keyword, with the term that stands
 * for it. The builder keeps every keyword as a term under the scorer's key
 * (decision 0011), so the term is found the way an added text is: by that key,
 * never by matching of our own.
 */
export function targetKeywords(brief: Brief): TargetKeyword[] {
  const also = brief.also ?? []
  const read = brief.competitors.filter((c) => !c.excluded)
  return [brief.keyword, ...also].map((keyword, i) => ({
    keyword,
    main: i === 0,
    term: brief.terms.find((t) => addedIn(t, [keyword]).length > 0) ?? null,
    off: (brief.off ?? []).some((t) => addedIn(t, [keyword]).length > 0),
    // Pages carry the keyword that found them only when there is more than one.
    pages: also.length > 0 ? read.filter((c) => c.keyword === keyword).length : read.length,
  }))
}

/** The IDs of the terms that stand for a target keyword, so the terms list can leave them to their own tab. */
export const keywordTermIds = (keywords: TargetKeyword[]) => new Set(keywords.flatMap((k) => (k.term ? [k.term.id] : [])))

const regions = new Intl.DisplayNames(['en-AU'], { type: 'region' })
/** "AU" as "Australia". An unknown code is shown as it is. */
export function countryName(code: string): string {
  try {
    return regions.of(code.toUpperCase()) ?? code
  } catch {
    return code
  }
}
