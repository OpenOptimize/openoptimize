import type { Brief, Term } from '@openoptimize/scorer'

/**
 * A word Google's Natural Language service recognised on the ranking pages, as the brief saved it.
 * `salience` is 0 to 1 for each page read, in the order of the term's own `uses`, and 0 where
 * Google did not find the word.
 */
export type Entity = {
  /** The builder's own name for it, which stays the same while the brief does. */
  id: string
  name: string
  type: string
  salience: number[]
  /** Averaged over every page read, as TF is: a page without the word counts as nought. */
  average: number
  wikipedia?: string
  /** The term it became or matched. Absent when it was left out of the terms. */
  term?: string
  /** Why it is not a term: the builder's reason, or `off` when the person left the term out. */
  out?: string
}

/** An entity as the builder saves it (decision 0078): only the pages it was found on, by their place among the pages read. */
export type SavedEntity = Omit<Entity, 'id' | 'salience' | 'average'> & { id?: string; mid?: string; salience: number; pages: { page: number; salience: number; mentions?: number }[] }
export type SavedGoogle = { error?: string; entities?: SavedEntity[]; unlisted?: number }

const savedOf = (brief: Brief): SavedGoogle | undefined => (brief as Brief & { google?: SavedGoogle }).google

/** The brief's entities. Empty for a brief built with no Google key, one where Google failed, and every older brief. */
export function entitiesOf(brief: Brief): Entity[] {
  const read = brief.terms[0]?.uses.length ?? 0
  // A term left out keeps its place in Google's list, which was saved when the brief was built.
  const off = new Set((brief.off ?? []).map((t) => t.id))
  return (savedOf(brief)?.entities ?? []).map(({ pages, salience, id, mid: _mid, ...rest }, index) => {
    const each = Array.from({ length: Math.max(read, ...pages.map((p) => p.page + 1)) }, () => 0)
    for (const p of pages) each[p.page] = p.salience
    const leftOut = rest.term !== undefined && off.has(rest.term)
    return { ...rest, ...(leftOut ? { term: undefined, out: 'off' } : {}), id: id ?? String(index), salience: each, average: salience }
  })
}

/** Words Google found on too few pages to list. */
export const unlistedOf = (brief: Brief): number => savedOf(brief)?.unlisted ?? 0

/** The entity behind a term Google also recognises. */
export const entityOf = (entities: Entity[], term: Pick<Term, 'id'>): Entity | undefined => entities.find((e) => e.term === term.id)

export const pagesWith = (e: Entity) => e.salience.filter((s) => s > 0).length

/** 0.034 as "3%". Anything under one per cent reads "<1%", and a page without the word "–". */
export const saliencePct = (s: number) => (s <= 0 ? '–' : s < 0.01 ? '<1%' : `${Math.round(s * 100)}%`)

const TYPES: Record<string, string> = {
  PERSON: 'Person',
  LOCATION: 'Place',
  ORGANIZATION: 'Organisation',
  EVENT: 'Event',
  WORK_OF_ART: 'Creative work',
  CONSUMER_GOOD: 'Product',
  OTHER: 'Other',
  UNKNOWN: 'Other',
}
/** Google's label for what the word is, in plain words. */
export const typeName = (type: string) => TYPES[type] ?? 'Other'

const OUT: Record<string, [string, string]> = {
  pages: ['On too few pages', 'A term has to be on at least 3 of the ranking pages.'],
  common: ['Everyday word', 'Too common in everyday English to be a useful target.'],
  place: ['Place name', 'Place names are left out unless they are part of your keyword.'],
  brand: ["A ranking site's name", 'It matches the name of a site that ranks, so it says little about the topic.'],
  repeat: ['Part of another term', 'A shorter or longer version is already in your terms, or the phrase is not usable as a term.'],
  few: ['Rarely a topic of its own', 'On enough pages, but on too few of them as a thing or a phrase in its own right.'],
  limit: ['Ranked below the limit', 'It passed every check, but the terms ranked above it filled the list.'],
  piece: ['Part of a longer phrase', 'The pages nearly always use it inside a longer phrase.'],
  joined: ['Not a set phrase', 'It has a word such as "of" or "for" in the middle, and most pages do not write it as one phrase.'],
  keyword: ['Word from your keyword', 'It describes or does something, and your keyword already has it.'],
  shape: ['Not the name of a thing', 'Terms name things. The pages use this word to describe or to do something.'],
  phrase: ['Not the shape of a term', 'It is longer than a term can be, or does not read as the name of a thing.'],
  off: ['Left out by you', 'You left this term out. Use it again from Left out, under Terms.'],
}
/** Why a word is not in the terms: a short label and one sentence behind it. */
export const outReason = (out: string | undefined): [string, string] => OUT[out ?? ''] ?? ['Not in terms', 'It did not pass the checks every term has to pass.']
