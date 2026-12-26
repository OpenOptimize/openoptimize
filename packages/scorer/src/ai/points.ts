// The brief's AI answer facts made ready to score: which say the same thing, and which answer the
// question (docs/decisions/0074, "Coverage"). Counting only: no model has a say in what a fact is worth.
import { contentStems, quantities, splitSentences } from './words.ts'

/** A fact as the brief keeps it. `samples` names the answers that gave it. */
export type AiFact = { text: string; samples: string[] }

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
  if (/\b(cost|price|how much (is|are|does|do) .*(cost|charge|pay))\b/.test(k)) return 'money'
  if (/\bhow (much|many)\b|\bwhat (temperature|size)\b/.test(k)) return 'amount'
  return 'other'
}

/** A digit, and later in the same clause a unit of time. */
const holdsTime = (text: string) =>
  text.split('.').some((part) => {
    const at = part.search(/\d/)
    return at >= 0 && /\b(sec|min|hour|day|week|month|year)/.test(part.slice(at))
  })

/** Whether a line holds the kind of answer an amount question asks for. */
export function holds(kind: Exclude<Asks, 'other'>, line: string): boolean {
  const text = line.toLowerCase()
  switch (kind) {
    case 'time':
      return holdsTime(text)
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

/** Facts grouped into points, in the brief's order: most repeated first. `answers` is how many answers the brief collected. */
export function pointsOf(keyword: string, facts: AiFact[], answers: number): AiPoint[] {
  const kind = asks(keyword)
  // Any question but one for an amount is answered by what a third of the answers say.
  const often = (samples: number) => samples > 0 && samples >= answers / 3
  const direct = (f: AiFact) => (kind === 'other' ? often(new Set(f.samples).size) : holds(kind, f.text))
  const topic = new Set(contentStems(keyword))
  const read = facts.map((f) => ({ fact: f, stems: new Set(contentStems(f.text).filter((w) => !MEASURES.has(w))), direct: direct(f) }))
  const groups: (typeof read)[] = []
  for (const mine of read) {
    const group = groups.find(([lead]) => {
      const shared = [...mine.stems].filter((w) => lead!.stems.has(w))
      const own = shared.filter((w) => !topic.has(w)).length
      // Facts that answer an amount question are short and mostly the amount ("Men: 2.6 litres"), so one shared word is enough for them.
      const need = mine.direct && kind !== 'other' ? 1 : 2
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

const plain = (s: string) => ` ${s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()} `

export type Pasted = {
  /** Whether a fact's whole wording stands in the draft, with enough others for it to be a pasted list. */
  fact: (text: string) => boolean
  /** Whether a sentence of the draft is one of those facts, or a piece of one. */
  line: (sentence: string) => boolean
  any: boolean
}

export function pastedIn(text: string, points: AiPoint[]): Pasted {
  const draft = splitSentences(text).map(plain).join('').replace(/ {2}/g, ' ')
  const found = points
    .flatMap((p) => p.facts)
    .map((f) => ({ f, words: plain(f) }))
    .filter(({ words }) => words.trim().split(' ').length >= COPIED_WORDS && draft.includes(words))
  const on = found.length >= COPIED ? found : []
  const facts = new Set(on.map((x) => x.f))
  return {
    fact: (t) => facts.has(t),
    line: (s) => {
      const line = plain(s)
      return line.trim() !== '' && on.some(({ words }) => line.includes(words) || words.includes(line))
    },
    any: on.length > 0,
  }
}
