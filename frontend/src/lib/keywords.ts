import type { Brief, Term } from '@openoptimize/scorer'
import { addedIn, scorerKey } from './format'

/** A keyword the page targets: the brief's own, or one it was asked to also cover. */
export type TargetKeyword = {
  keyword: string
  main: boolean
  /** The brief term the builder made for it, which the scorer counts. Absent when it was left out, or on a brief built before keywords were kept as terms. */
  term: Term | null
  /** Every term in the brief the scorer counts as this keyword: an older brief can hold two spellings as separate terms. */
  terms: Term[]
  /** Left out by a person, so not scored. */
  off: boolean
  /** No term because the brief predates builder 0.7.0, which keeps every keyword as a term. A rebuild adds one. */
  old: boolean
  /** True when the brief has no "also cover" keywords, so every page read is listed under the main keyword. */
  alone: boolean
  /** Pages listed under this keyword: for the main keyword every page its search gave, for an "also cover" keyword the ones its search added. */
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
  const old = builtBefore(brief.builder, KEYWORD_TERMS)
  return [brief.keyword, ...also].map((keyword, i) => {
    // A term still in the brief wins: an older brief can hold two terms the scorer counts the same,
    // and with one left out the other still counts the keyword's uses.
    // A keyword with no words the scorer counts (such as "$") would match every other such term, so only its own text does.
    const own = scorerKey(keyword) === ''
    const counts = (t: Term) => (own ? t.term.toLowerCase() === keyword.toLowerCase() : addedIn(t, [keyword]).length > 0)
    const terms = brief.terms.filter(counts)
    const term = terms[0] ?? null
    const off = !term && (brief.off ?? []).some(counts)
    return {
      keyword,
      main: i === 0,
      term,
      terms,
      off,
      old: !term && !off && old,
      // Pages carry the keyword that found them only when there is more than one, and a page is
      // listed once, under the first keyword that found it (decision 0011).
      pages: also.length > 0 ? read.filter((c) => c.keyword === keyword).length : read.length,
      alone: also.length === 0,
    }
  })
}

/** The builder version that keeps the main keyword as a term whatever the pages say (methodology, "The keyword as a term"). */
const KEYWORD_TERMS = [0, 7, 0]

/** Whether a builder version such as "0.5.2" is older than `than`. An unreadable version counts as current. */
export function builtBefore(version: string | undefined, than: number[]): boolean {
  const parts = /^(\d+)\.(\d+)\.(\d+)/.exec(version ?? '')?.slice(1).map(Number)
  if (!parts) return false
  for (let i = 0; i < than.length; i++) if (parts[i] !== than[i]) return parts[i]! < than[i]!
  return false
}

/** Whether this server would build the brief with newer rules than it was built with. */
export function outdated(built: string, current: string | undefined): boolean {
  const now = /^(\d+)\.(\d+)\.(\d+)/.exec(current ?? '')?.slice(1).map(Number)
  return now !== undefined && builtBefore(built, now)
}

/** The IDs of the terms that stand for a target keyword, so the terms list can leave them to their own tab. */
export const keywordTermIds = (keywords: TargetKeyword[]) => new Set(keywords.flatMap((k) => k.terms.map((t) => t.id)))

const regions = new Intl.DisplayNames(['en-AU'], { type: 'region' })
/** "AU" as "Australia". An unknown code is shown as it is. */
export function countryName(code: string): string {
  try {
    return regions.of(code.toUpperCase()) ?? code
  } catch {
    return code
  }
}
