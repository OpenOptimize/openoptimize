// The words a page could be linked by, taken from the anchor phrases and terms its profile holds.
// The site index keeps titles and headings whole ("Gutter guards: what they cost"), and a sentence
// rarely holds one whole, so each is cut to the part that names the page.
import { BREAK, tokenize, tokenizeSpans } from '../tokenize.ts'

/** The most words in a phrase. Longer than this is a sentence, not a link. */
export const MAX_PHRASE_WORDS = 6

// Taken off both ends of a phrase, never out of its middle. Function words only: a word that says
// what the page is ("guide", "cost") stays. So do "do", "can" and "should", since "gutter guards
// work" says something else than "do gutter guards work", and "was", which the matcher reads as
// "WA". English only, as briefs are.
const EDGE = new Set(
  tokenize(
    'a an the and or but if so as of in on at to for from by with without into about vs versus ' +
      'is are it its this that these those there here i you we they my your our their us me them ' +
      'who which what when where why how',
  ),
)

/** The words of a name that say what the page is about: no function words, no bare numbers. */
export const mainWords = (tokens: string[]): string[] => tokens.filter((t) => t !== BREAK && !EDGE.has(t) && !/^\d+$/.test(t))

/**
 * Whether words the matcher found are the phrase's own. It ignores capitals and plurals, so "IT
 * support" also finds "it supports", and "cleaning WA" finds "cleaning was". A word written in
 * capitals has to be the same word in the draft, and in capitals too when it is otherwise a function word.
 */
export function sameWords(phrase: string, used: string): boolean {
  const a = wordsOf(phrase)
  const b = wordsOf(used)
  const shouted = phrase === phrase.toUpperCase()
  return a.every((word, i) => {
    const have = b[i] ?? ''
    if (have.toLowerCase() === 'was') return word.toLowerCase() === 'was'
    if (shouted) return true
    const capitals = /^[A-Z]{2,}$/.test(word) || (word === 'A' && i === a.length - 1)
    if (!capitals || have.startsWith(word)) return true
    return !EDGE.has(word.toLowerCase()) && have.toLowerCase() === word.toLowerCase()
  })
}

/** The words of a text as written. */
function wordsOf(text: string): string[] {
  const { tokens, at } = tokenizeSpans(text)
  return tokens.flatMap((t, i) => (t === BREAK ? [] : [at ? text.slice(at[2 * i]!, at[2 * i + 1]!) : t]))
}

/** The separators titles use that the tokeniser does not already end a phrase at. */
const SEPARATOR = /\s(?:-|·|»|::)\s/

// The same separators as the site index looks for (`SEPARATORS` in `engine/profile.py`).
const TITLE_SEPARATOR = /\s(?:\||-|–|—|·|::|»|\/)\s/

/** A title in two: what comes before its first separator, and what comes after. Null with no separator. */
export function splitTitle(title: string): { lead: string; rest: string } | null {
  const found = TITLE_SEPARATOR.exec(title)
  if (!found || !title.slice(0, found.index).trim()) return null
  return { lead: title.slice(0, found.index).trim(), rest: title.slice(found.index + found[0].length).trim() }
}

export type Core = { text: string; key: string; words: number }

/**
 * The part of a title, heading or search that names the page: up to its first colon, bracket,
 * dash or other break, without the function words at its ends. Null when nothing is left, or
 * more than six words are. `key` is the text as the matcher reads it: equal keys match the same uses.
 */
export function coreOf(text: string): Core | null {
  const part = text.split(SEPARATOR).find((p) => tokenize(p).some((t) => t !== BREAK)) ?? ''
  const { tokens, at } = tokenizeSpans(part)
  let start = tokens[0] === BREAK ? 1 : 0
  let end = tokens.indexOf(BREAK, start)
  if (end < 0) end = tokens.length
  // "IT support" and "US visa" are named by their capitals, unless everything is in capitals.
  const shouted = part === part.toUpperCase()
  const wordAt = (i: number) => (at ? part.slice(at[2 * i]!, at[2 * i + 1]!) : '')
  const edge = (i: number) => EDGE.has(tokens[i]!) && (shouted || !/^[A-Z]{2,}$/.test(wordAt(i)))
  while (start < end && edge(start)) start++
  // So is a closing "A" ("vitamin A").
  while (end > start && (shouted || wordAt(end - 1) !== 'A') && edge(end - 1)) end--
  const words = end - start
  if (words < 1 || words > MAX_PHRASE_WORDS) return null
  const key = tokens.slice(start, end).join(' ')
  return { text: at ? part.slice(at[2 * start]!, at[2 * end - 1]!) : key, key, words }
}
