// The two-group score worked out from ticks (#206): coverage 70, answer up front 15, easy to quote 15.
// A model only says which sentences state which fact. Everything here is counting. Throwaway spike code.
import type { Draft, Label } from '../m2/cases.ts'
import { prepare, ranked } from './closest.ts'

export const WEIGHTS = { coverage: 70, upFront: 15, quotable: 15 }
/** The facts most AI answers agree on are the closest thing to "the answer". */
export const TOP_FACTS = 3
export const OPENING_WORDS = 100
export const QUOTE_WORDS = 40
/** A sentence that opens by pointing at the one before it makes no sense when quoted alone. */
const POINTS_BACK = /^\W*(it|its|it['’]s|this|that|these|those|they|their|he|she|such|however|but|and|so|also|then|otherwise|instead)\b/i

export type Ticks = Record<string, { label: Label; at: number[] }>
export interface Score {
  total: number
  coverage: number
  upFront: number
  quotable: number
  counts: { covered: number; facts: number; upFront: number; top: number; quotable: number }
}

const words = (s: string) => s.split(/\s+/).filter(Boolean).length
const samples = (f: Draft['facts'][number]): number => {
  const s = (f as { samples?: unknown }).samples
  return Array.isArray(s) ? s.length : Number(s ?? 0)
}

export function score(d: Draft, ticks: Ticks): Score {
  const p = prepare(d.text)
  let before = 0
  /** Whether each sentence starts within the opening. */
  const early = p.sentences.map((s) => {
    const at = before
    before += words(s)
    return at < OPENING_WORDS
  })
  const covered = d.facts.filter((f) => ticks[f.id]?.label === 'covered')
  const top = [...d.facts].sort((a, b) => samples(b) - samples(a)).slice(0, TOP_FACTS)
  const upFront = top.filter((f) => covered.includes(f) && ticks[f.id].at.some((i) => early[i])).length
  const quotable = covered.filter((f) => {
    // Of the sentences that state the fact, the one closest to it is the one an engine would lift.
    const at = new Set(ticks[f.id].at)
    const best = ranked(p, f).find((i) => at.has(i)) ?? ticks[f.id].at[0]
    return best !== undefined && words(p.sentences[best]) <= QUOTE_WORDS && !POINTS_BACK.test(p.sentences[best])
  }).length
  const share = (n: number, of: number) => (of ? n / of : 0)
  const parts = {
    coverage: WEIGHTS.coverage * share(covered.length, d.facts.length),
    upFront: WEIGHTS.upFront * share(upFront, top.length),
    quotable: WEIGHTS.quotable * share(quotable, covered.length),
  }
  return {
    total: Math.round(parts.coverage + parts.upFront + parts.quotable),
    ...parts,
    counts: { covered: covered.length, facts: d.facts.length, upFront, top: top.length, quotable },
  }
}
