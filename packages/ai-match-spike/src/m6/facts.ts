// The fact list made ready to score (#208): which facts answer the question, and which say the same thing.
// Counting only: no model has a say in what a fact is worth. Throwaway spike code.
import { contentStems, quantities } from '../m2/text.ts'

export interface Listed { id: string; text: string; samples: string[] }
export interface Point {
  /** Its most repeated fact, the one a tip shows. */
  lead: Listed
  facts: Listed[]
  /** Answers that give any of them. */
  answers: number
  direct: boolean
  weight: number
}

export const DIRECT = 3
export const SIDE = 1
/** Of the shorter fact's main words, how many the other must share to be the same point. */
export const SAME_WORDS = 0.6

const TIME = /^(sec|min|hour|hr|day|night|week|fortnight|month|year|yr)/
const MONEY = /^(\$|aud|usd|dollar|cent)/
const MONTHS = /\b(january|february|march|april|may|june|july|august|september|october|november|december|spring|summer|autumn|winter|morning|afternoon|evening)\b/i
const OFTEN = /\b(daily|weekly|monthly|yearly|annually|once|twice|times|every|each)\b/i

/** Words that only measure: two facts that share them may still be about different things. */
const MEASURES = new Set(contentStems('litre liter cup glass gram kilogram kilo pound ounce kilometre kilometer mile metre inch centimetre watt kilowatt kw kg km lb ml g l per average typical typically around about roughly recommendation recommended general generally usually daily weekly day week month year hour minute aud usd dollar'))

type Kind = 'time' | 'often' | 'when' | 'money' | 'amount' | 'other'
export function asks(keyword: string): Kind {
  const k = keyword.toLowerCase()
  if (/\bhow often\b/.test(k)) return 'often'
  if (/\bhow long\b/.test(k)) return 'time'
  if (/^when\b|\bbest time\b/.test(k)) return 'when'
  if (/\b(cost|price|how much (is|are|does|do) .*(cost|charge|pay))\b/.test(k)) return 'money'
  if (/\bhow (much|many)\b|\bwhat (temperature|size)\b/.test(k)) return 'amount'
  return 'other'
}

/** A question with an amount for an answer is answered by facts holding that kind of amount. Any other, by the facts a third of the answers give. */
export function isDirect(kind: Kind, f: Listed, answers: number): boolean {
  const q = quantities(f.text)
  const text = f.text.toLowerCase()
  switch (kind) {
    case 'time': return /\d[^.]*\b(sec|min|hour|day|week|month|year)/.test(text)
    case 'often': return OFTEN.test(text) && (q.length > 0 || /\b(daily|weekly|monthly|yearly|annually|once|twice|every)\b/.test(text))
    case 'when': return MONTHS.test(text)
    case 'money': return /[$€£]\s?\d|\b(aud|usd)\s?\$?\d|\d\s?(dollars|cents)/.test(text)
    case 'amount': return q.length > 0
    default: return f.samples.length >= answers / 3
  }
}

export function points(keyword: string, facts: Listed[], answers: number): Point[] {
  const kind = asks(keyword)
  const topic = new Set(contentStems(keyword))
  const stems = new Map(facts.map((f) => [f.id, new Set(contentStems(f.text).filter((w) => !MEASURES.has(w)))]))
  const groups: Listed[][] = []
  // Most repeated first, as the brief lists them; each joins the first group whose lead it matches.
  for (const f of facts) {
    const mine = stems.get(f.id)!
    const g = groups.find((x) => {
      const lead = stems.get(x[0].id)!
      const shared = [...mine].filter((w) => lead.has(w))
      const own = shared.filter((w) => !topic.has(w)).length
      const both = isDirect(kind, f, answers)
      // Facts that answer the question are short and mostly amounts ("Men: 2.6 litres"), so one shared word is enough for them.
      return own >= (both && kind !== 'other' ? 1 : 2) && shared.length >= SAME_WORDS * Math.min(mine.size, lead.size) && both === isDirect(kind, x[0], answers)
    })
    if (g) g.push(f)
    else groups.push([f])
  }
  return groups.map((g) => {
    const seen = new Set(g.flatMap((f) => f.samples)).size
    const direct = g.some((f) => isDirect(kind, f, answers)) || (kind === 'other' && seen >= answers / 3)
    return { lead: g[0], facts: g, answers: seen, direct, weight: direct ? DIRECT : SIDE }
  })
}
