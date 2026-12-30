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
    'a an the and or but if so as of in on at to for from by with without into near about vs versus ' +
      'is are it its this that these those there here i you we they my your our their us me them ' +
      'who which what when where why how',
  ),
)

/** Words that say nothing of what a page is about: "Best overall" and "Average cost" fit many. */
const GENERIC = new Set(tokenize('best top cost price guide review tip'))

/** The words of a name that say what the page is about: no function words, generic words or bare numbers. */
export const mainWords = (tokens: string[]): string[] => tokens.filter((t) => t !== BREAK && !EDGE.has(t) && !GENERIC.has(t) && !/^\d+$/.test(t))

/** Every word but function words, for a name with no main words: "price guide", or "2025". */
export const contentWords = (tokens: string[]): string[] => tokens.filter((t) => t !== BREAK && !EDGE.has(t))

/**
 * Whether words the matcher found are the phrase's own. It ignores capitals and plurals, so "IT
 * support" also finds "it supports", and "cleaning WA" finds "cleaning was". A word written in
 * capitals has to be the same word in the draft, and in capitals too when it is otherwise a function word.
 */
export function sameWords(phrase: string, used: string): boolean {
  const a = wordsOf(phrase)
  const b = wordsOf(used)
  // The matcher drops the signs that tell "C#", "C++" and "C" apart.
  const signs = (text: string) => (text.match(/(?<=[\p{L}\p{N}])[#+]+/gu) ?? []).join(' ')
  if (signs(phrase) !== signs(used)) return false
  const shouted = phrase === phrase.toUpperCase()
  return a.every((word, i) => {
    const have = b[i] ?? ''
    if (have.toLowerCase() === 'was') return word.toLowerCase() === 'was'
    if (i === 0 && NAMES.has(word.toLowerCase())) return /^[A-Z]{2,}$/.test(have)
    // The matcher also reads "its" as "it": "managed its services" is not "managed it services".
    if (NAMES.has(word)) return have.toLowerCase() === word
    if (shouted) return true
    const capitals = /^[A-Z]{2,}$/.test(word) || (word === 'A' && i === a.length - 1)
    if (!capitals || have.startsWith(word)) return true
    return !EDGE.has(word.toLowerCase()) && have.toLowerCase() === word.toLowerCase()
  })
}

/** The words of a text as written. */
export function wordsOf(text: string): string[] {
  const { tokens, at } = tokenizeSpans(text)
  return tokens.flatMap((t, i) => (t === BREAK ? [] : [at ? text.slice(at[2 * i]!, at[2 * i + 1]!) : t]))
}

/** The separators titles use that the tokeniser does not already end a phrase at. */
const SEPARATOR = /\s(?:-|·|•|»|::)\s|-{2,}/

const NAMES = new Set(['it', 'us'])
/** Kept at the start: an address and most searches write "in-ground pools" with no hyphen, and "ground pools" is also in "above ground pools". */
const LEADING = new Set(['in', 'on', 'at'])
/** Kept at the end: "online check in", "single sign on". */
const CLOSING = new Set(['in', 'on'])
const YES_NO = new Set(['is', 'are'])
const ASKING = new Set(tokenize('who which what when where why how'))
/** "How to feed it" is about feeding, and "what is rye" about rye. "How much does it cost" says nothing with its start gone. */
const leadsIn = (word: string, next: string): boolean => next === 'to' || ((word === 'what' || word === 'who') && (next === 'is' || next === 'are'))

/** Whether a pattern of three characters stands around a place in a text, with the place on either side of the middle one. */
const around = (text: string, at: number, pattern: RegExp): boolean => pattern.test(text.slice(Math.max(0, at - 2), at + 1)) || pattern.test(text.slice(Math.max(0, at - 1), at + 2))
/** Whether a place cuts a hyphenated word in two, as before "ground" in "in-ground". */
const cutsWord = (text: string, at: number): boolean => around(text, at, /^[^\s-]-[^\s-]$/)
/** Whether a place cuts a number in two, as before "500" in "2,500" or after "2" in "2.1". */
const cutsNumber = (text: string, at: number): boolean => around(text, at, /^\d[.,/]\d$/)

/** The furthest an address is looked for around some words. */
const ADDRESS_REACH = 200
/** Whether a place is inside a web or email address typed as plain text. */
function inAddress(text: string, at: number): boolean {
  const before = /\S*$/.exec(text.slice(Math.max(0, at - ADDRESS_REACH), at))![0]
  const after = /^\S*/.exec(text.slice(at, at + ADDRESS_REACH))![0]
  return /:\/\/|@|[A-Za-z0-9]\.[a-z]{2,}/.test(before + after)
}

/** Whether words the matcher found in a draft can carry a link: not part of a word, number or address, nor two sides of a dash. */
export const linkable = (text: string, from: number, to: number): boolean =>
  ![from, to].some((at) => cutsWord(text, at) || cutsNumber(text, at) || inAddress(text, at)) && !SEPARATOR.test(text.slice(from, to))

export type Core = { text: string; key: string; words: number }
/** One part of a title: `text`, all of it as written, its core, or null when it has none fit for a link, `name`, the core's key however long it is, its words as the matcher reads them, and whether it asks a question. */
export type Part = { text: string; core: Core | null; name: string | null; tokens: string[]; asks: boolean }

/**
 * A title, heading or search in parts, split at each colon, bracket, dash or other break. A part's
 * core leaves out the function words at its ends, unless it asks a question that needs them, and
 * holds at most six words. `key` is the text as the matcher reads it: equal keys match the same uses.
 */
export function partsOf(text: string): Part[] {
  // "IT support" and "US visa" are named by their capitals, unless everything is in capitals.
  const shouted = text === text.toUpperCase()
  const parts: Part[] = []
  for (const piece of text.split(SEPARATOR)) {
    const { tokens, at } = tokenizeSpans(piece)
    for (let from = 0; from < tokens.length; from++) {
      if (tokens[from] === BREAK) continue
      let to = tokens.indexOf(BREAK, from)
      if (to < 0) to = tokens.length
      const core = coreIn(piece, tokens, at, from, to, shouted)
      // A stop inside a title is mostly an abbreviation ("Veneers vs. Crowns", "St. Kilda"), and one word before a
      // comma or a slash starts a list. What comes before is then half a name, which would fit another page better.
      const goesOn = tokens.slice(to).some((t) => t !== BREAK)
      const stop = at && goesOn ? piece.charAt(at[2 * to]!) : ''
      const half = stop === '.' || (core?.words === 1 && (stop === ',' || stop === '/'))
      const text = at ? piece.slice(at[2 * from]!, at[2 * to - 1]!) : tokens.slice(from, to).join(' ')
      parts.push({ text, core: half || !core || core.words > MAX_PHRASE_WORDS ? null : core, name: half || !core ? null : core.key, tokens: tokens.slice(from, to), asks: asks(tokens, from, to) })
      from = to
    }
  }
  return parts
}

/** Whether these words ask a question that says nothing with its first word gone. */
const asks = (tokens: string[], from: number, to: number): boolean => to - from > 1 && ASKING.has(tokens[from]!) && !leadsIn(tokens[from]!, tokens[from + 1]!)

function coreIn(piece: string, tokens: string[], at: number[] | null, from: number, to: number, shouted: boolean): Core | null {
  let start = from
  let end = to
  const wordAt = (i: number) => (at ? piece.slice(at[2 * i]!, at[2 * i + 1]!) : '')
  // "Sign-on" and "in-ground" are one word each.
  const joined = (i: number) => at !== null && ((i > from && cutsWord(piece, at[2 * i]!)) || (i + 1 < to && cutsWord(piece, at[2 * i + 1]!)))
  const edge = (i: number) => EDGE.has(tokens[i]!) && !joined(i) && (shouted || !/^[A-Z]{2,}$/.test(wordAt(i)))
  // Half a number the tokeniser breaks is no name: "500 litre tank" from "2,500 litre tank", "WCAG 2" from "WCAG 2.2".
  if (at && cutsNumber(piece, at[2 * to - 1]!)) {
    // "Emergency plumber 24/7" ends in a number of its own, which goes.
    const last = tokens.length === to + 2 && /^\d+$/.test(tokens[to + 1]!) && /^\d+$/.test(tokens[to - 1]!)
    if (!last || piece.charAt(at[2 * to - 1]!) !== '/') return null
    end--
  }
  if (at && cutsNumber(piece, at[2 * from]!)) {
    if (!/(^|\D)24\/$/.test(piece.slice(Math.max(0, at[2 * from]! - 4), at[2 * from]!)) || tokens[from] !== '7') return null
    start++
  }
  if (!asks(tokens, from, to)) {
    // Few titles or searches start with the pronouns "it" and "us": those are "IT support" and "US visa" in lower case.
    // "A" before a single letter is no article: "a b testing" is how an address writes "A/B testing".
    const letters = (i: number) => tokens[i] === 'a' && i + 1 < to && /^[a-z]$/.test(tokens[i + 1]!)
    while (start < end && edge(start) && !LEADING.has(tokens[start]!) && !letters(start) && !(start === from && NAMES.has(tokens[start]!))) start++
    // So is a closing "A" ("vitamin A").
    // The end of a question is part of what it says: "worth it", "made of".
    const asked = tokens.slice(from, start).some((t) => YES_NO.has(t))
    const worthIt = (i: number) => tokens[i] === 'it' && tokens[i - 1] === 'worth'
    while (!asked && end > start && !worthIt(end - 1) && !(CLOSING.has(tokens[end - 1]!) && end - start > 1) && (shouted || wordAt(end - 1) !== 'A') && edge(end - 1)) end--
  }
  const words = end - start
  if (words < 1) return null
  const key = tokens.slice(start, end).join(' ')
  return { text: at ? piece.slice(at[2 * start]!, at[2 * end - 1]!) : key, key, words }
}

/** The parts that could name a page: not a bare number, such as the "24" of "24/7 plumber". */
export const namingParts = (text: string): Part[] => partsOf(text).filter((p) => p.tokens.some((t) => !/^\d+$/.test(t)))

/** The part that names the page when nothing says otherwise: the first. */
export const coreOf = (text: string): Core | null => namingParts(text)[0]?.core ?? null

// Words an ordinary sentence is full of. A name made of nothing else is a stock one, such as "Get started",
// "What we do" or "What's on", and the same words in a draft are seldom about that page.
const EVERYDAY = new Set(
  tokenize(
    "do does did can could should will would be been was were have has had not no yes get getting started start go going come coming back " +
      "make made take give say see view look read learn find know need want help work works working talk let let's meet team touch call contact " +
      "ask choose use used using try buy buying book shop order sell sale offer offers join sign log check out up off down over after before " +
      "again now soon today here's what's who's new news latest next first last more most less all any some every other own same good right " +
      "one way thing things time expect thank thanks happen happens next matter matters story blog home page",
  ),
)
/** Whether a phrase, by its key, says nothing about its page: everyday words alone, or a number in a series. */
export const isStock = (key: string): boolean =>
  key.split(' ').every((t) => EDGE.has(t) || GENERIC.has(t) || EVERYDAY.has(t)) || /^(page|part|step|day|week|chapter|lesson|episode) \d+$/.test(key)

const UNITS = new Set(tokenize('mm cm m km inch inches foot feet ft mg g kg ml l litre liter kw kwh watt volt amp mb gb tb'))
/** Whether a phrase, by its key, starts in the middle of a size: "cm cast iron skillet" fits every size of skillet. */
export const startsInSize = (key: string): boolean => UNITS.has(key.split(' ')[0]!)
