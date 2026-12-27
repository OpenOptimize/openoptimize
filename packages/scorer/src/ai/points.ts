// The brief's AI answer facts made ready to score: which say the same thing, and which answer the
// question (docs/decisions/0074, "Coverage"). Counting only: no model has a say in what a fact is worth.
import { contentStems, fold, quantities, seen, splitSentences } from './words.ts'

/** A fact as the brief keeps it. `samples` names the answers that gave it, `about` the product or other thing it is about. */
export type AiFact = { text: string; samples: string[]; about?: string }

/** Facts that say the same thing. Covering any of them covers the point. */
export type AiPoint = {
  /** The fact most answers give: the one to show. */
  lead: string
  facts: string[]
  /** How many answers give any of them. */
  answers: number
  /** It answers the question itself. */
  direct: boolean
  weight: number
}

/** What a point that answers the question weighs, against any other. */
export const DIRECT = 3
export const SIDE = 1
/** Of the shorter fact's main words, the share the other must hold to be the same point. */
const SAME_WORDS = 0.6

const MONTHS = /\b(january|february|march|april|may|june|july|august|september|october|november|december|spring|summer|autumn|winter|morning|afternoon|evening)\b/
const OFTEN = /\b(daily|weekly|monthly|yearly|annually|once|twice|times|every|each)\b/
const OFTEN_ALONE = /\b(daily|weekly|monthly|yearly|annually|once|twice|every)\b/

// Words that only measure: two facts that share them may still be about different things.
const MEASURES = new Set(
  contentStems(
    'litre liter cup glass gram kilogram kilo pound ounce kilometre kilometer mile metre inch centimetre watt kilowatt kw kg km lb ml g l per average typical typically around about roughly recommendation recommended general generally usually daily weekly day week month year hour minute aud usd dollar',
  ),
)

/** The kind of answer a keyword wants. "other" is anything that does not ask for an amount. */
export type Asks = 'time' | 'often' | 'when' | 'money' | 'amount' | 'other'

export function asks(keyword: string): Asks {
  const k = keyword.toLowerCase()
  if (/\bhow often\b/.test(k)) return 'often'
  if (/\bhow long\b/.test(k)) return 'time'
  if (/^when\b|\bbest time\b/.test(k)) return 'when'
  // Two steps, not one pattern with .* in it: that takes time that grows with the square of the keyword.
  const howMuch = k.search(/\bhow much (is|are|does|do) /)
  if (/\b(cost|price)\b/.test(k) || (howMuch >= 0 && /\b(charge|pay)\b/.test(k.slice(howMuch)))) return 'money'
  if (/\bhow (much|many)\b|\bwhat (temperature|size)\b/.test(k)) return 'amount'
  return 'other'
}

const TIME_UNIT = /^(secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|nights?|weeks?|months?|years?|yrs?)$/
/** How far on a unit can be from its number: "2 to 3 business days". */
const UNIT_WITHIN = 3
/** After one of these, the unit is no longer the number's: "three countries this year". */
const NOT_ITS_UNIT = new Set(['.', 'per', 'a', 'time', 'times', 'this', 'last', 'next', 'each', 'every', 'the', 'in', 'on', 'of', 'for', 'at', 'by', 'from', 'with'])

/** A number, in digits or words, and its unit of time a few words on. "Twice a day" says how often, not how long. */
function holdsTime(line: string): boolean {
  const words = fold(line).match(/\d+(?:\.\d+)?|[a-z]+|\.(?=\s|$)/g) ?? []
  return words.some((w, i) => {
    if (!/^\d/.test(w)) return false
    for (let k = i + 1; k <= i + UNIT_WITHIN && k < words.length; k++) {
      const next = words[k]!
      if (NOT_ITS_UNIT.has(next)) return false
      // Not "H": a 2H pencil.
      if (next === 'h') return k === i + 1 && /\d\s*h\b/.test(line)
      // "3 pans in the second drawer" is a place in a row.
      if (TIME_UNIT.test(next) && (next !== 'second' || k === i + 1)) return true
    }
    return false
  })
}

/** Whether a line holds the kind of answer an amount question asks for. */
export function holds(kind: Exclude<Asks, 'other'>, line: string): boolean {
  const text = line.toLowerCase()
  switch (kind) {
    case 'time':
      return holdsTime(line)
    case 'often':
      return OFTEN.test(text) && (OFTEN_ALONE.test(text) || quantities(line).length > 0)
    case 'when':
      return MONTHS.test(text)
    case 'money':
      return /[$€£]\s?\d|\b(aud|usd)\s?\$?\d|\d\s?(dollars|cents)/.test(text)
    case 'amount':
      return quantities(line).length > 0
  }
}

/**
 * The words and numbers of a product's name. "C660" and "C615G", or "One" and "Five", are what tell two products
 * apart, so none is left out but joining words. Plain words are stemmed: "paints" and "paint" are one thing.
 */
function nameOf(about: string | undefined): Set<string> {
  const words = fold(about ?? '').replace(/'/g, '').match(/[\p{L}\p{N}]+/gu) ?? []
  return new Set(words.filter((w) => !/^(the|this|and|or)$/.test(w)).map((w) => (/^[a-z]+$/.test(w) ? (contentStems(w)[0] ?? w) : w)))
}

/** Whether two names are one product: all of the shorter is in the longer, as "Acme S340" is in "Acme SoloCam S340". */
function sameName(a: Set<string>, b: Set<string>): boolean {
  const [short, long] = a.size <= b.size ? [a, b] : [b, a]
  return (short.size > 0 || long.size === 0) && [...short].every((w) => long.has(w))
}

/** Facts grouped into points, in the brief's order: most repeated first. `answers` is how many answers the brief collected. */
export function pointsOf(keyword: string, facts: AiFact[], answers: number): AiPoint[] {
  const kind = asks(keyword)
  // Any question but one for an amount is answered by what a third of the answers say.
  const often = (samples: number) => samples > 0 && samples >= answers / 3
  const direct = (f: AiFact) => (kind === 'other' ? often(new Set(f.samples).size) : holds(kind, f.text))
  const topic = new Set(contentStems(keyword))
  const read = facts.map((f) => {
    // What is said of a product is compared apart from its name: two remarks are not alike for naming it.
    const naming = new Set(contentStems(f.about ?? ''))
    return { fact: f, name: nameOf(f.about), stems: new Set(contentStems(f.text).filter((w) => !MEASURES.has(w) && !naming.has(w))), direct: direct(f) }
  })
  const groups: (typeof read)[] = []
  for (const mine of read) {
    const group = groups.find((all) => {
      const [lead] = all
      // Every one of them, not just the first: "Acme" is in both "Acme A1" and "Acme B2", which are not one product.
      if (!all.every((x) => sameName(mine.name, x.name))) return false
      // "Oil-based paint: 6 to 8 hours" is its name and the amount, with no other word to share. The names have to be the
      // same then: a longer one can hold a stage of it, as in "Oil-based paint, full cure".
      if (mine.name.size > 0 && mine.direct && lead!.direct && kind !== 'other' && !mine.stems.size && !lead!.stems.size) return mine.name.size === lead!.name.size
      const shared = [...mine.stems].filter((w) => lead!.stems.has(w))
      const own = shared.filter((w) => !topic.has(w)).length
      // Facts that answer an amount question are short and mostly the amount ("Men: 2.6 litres"), so one shared word is enough for them.
      // So is a remark on a product with its name taken off ("4K resolution").
      const brief = mine.name.size > 0 && Math.min(mine.stems.size, lead!.stems.size) === 1
      const need = (mine.direct && kind !== 'other') || brief ? 1 : 2
      return mine.direct === lead!.direct && own >= need && shared.length >= SAME_WORDS * Math.min(mine.stems.size, lead!.stems.size)
    })
    if (group) group.push(mine)
    else groups.push([mine])
  }
  return groups.map((g) => {
    const seen = new Set(g.flatMap((x) => x.fact.samples)).size
    const answersIt = g.some((x) => x.direct) || (kind === 'other' && often(seen))
    return { lead: g[0]!.fact.text, facts: g.map((x) => x.fact.text), answers: seen, direct: answersIt, weight: answersIt ? DIRECT : SIDE }
  })
}

/** This many facts pasted word for word, and none of the pasted ones count. */
export const COPIED = 3
/** A shorter fact can stand in a draft by chance. */
const COPIED_WORDS = 5

/** Words between single spaces. "1.5" stays one number, and "long-handled" is one word however a line breaks it. */
const plain = (s: string) => ` ${seen(s).toLowerCase().replace(/(\d)[.,](?=\d)/g, '$1·').replace(/(\p{L})[-‐‑](?=\p{L})/gu, '$1').replace(/[^\p{L}\p{N}·]+/gu, ' ').trim()} `

/** A list's own number or letter, as in "4) ". */
const MARKER = /^\s*\(?(?:\d{1,3}|[a-z])[.)]\s+/i

export type Pasted = {
  /** Whether a fact stands in the draft word for word, among enough others to be a pasted list. */
  fact: (text: string) => boolean
  /** Whether a sentence comes from the list: a fact, or mostly words pasted with one. It need not still be in the draft. */
  line: (sentence: string) => boolean
  any: boolean
}

export function pastedIn(text: string, points: AiPoint[]): Pasted {
  // Each sentence and where it starts, all in one line of single spaces.
  let draft = ' '
  const sentences = splitSentences(text).map((s) => {
    const words = plain(s).slice(1)
    const at = draft.length
    // "down-" at the end of a line and "pipes" on the next are one word.
    draft += words === ' ' ? '' : /\p{L}[-‐‑]$/u.test(s) ? words.trimEnd() : words
    return { s, at }
  })
  const listed = points.flatMap((p) => p.facts).map((f) => ({ f, words: plain(f), long: f.split(/[^\p{L}\p{N}]+/u).filter(Boolean).length >= COPIED_WORDS })).filter((x) => x.words.trim())
  const there = listed.filter((x) => draft.includes(x.words))
  const found = there.filter((x) => x.long)
  if (found.length < COPIED) return { fact: () => false, line: () => false, any: false }

  // Which of the draft's letters stand in a listed fact, so one spread over two sentences is still found.
  // A short fact cannot turn the guard on, but once it is on it is still a line of the list.
  const taken = new Uint8Array(draft.length)
  for (const { words } of there)
    for (let at = draft.indexOf(words); at >= 0; at = draft.indexOf(words, at + 1)) taken.fill(1, at + 1, at + words.length)
  const whole = new Map(listed.map((x) => [x.words, x.f]))
  const same = (s: string) => whole.get(plain(s)) ?? whole.get(plain(s.replace(MARKER, '')))
  const facts = new Set(found.map((x) => x.f))
  const lines = new Set<string>()
  sentences.forEach(({ s, at }, i) => {
    const short = same(s)
    if (short !== undefined) facts.add(short)
    const end = sentences[i + 1]?.at ?? draft.length
    const here = taken.subarray(at, end).reduce((n, x) => n + x, 0)
    if (here > 0 && 2 * here >= end - at) lines.add(s)
  })
  return { fact: (t) => facts.has(t), line: (s) => lines.has(s) || same(s) !== undefined || listed.some((x) => x.long && plain(s).includes(x.words)), any: true }
}
