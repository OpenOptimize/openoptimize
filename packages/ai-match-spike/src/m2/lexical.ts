// Deterministic matchers for spike 2 (#206): no model, no network, no randomness.
// Each fact is compared with every run of 1 to 3 adjacent sentences in the draft.
// Throwaway spike code.
import type { Fact, Label } from './cases.ts'
import { agrees, allStems, contentStems, hasNegation, oppositeIn, quantities, splitSentences, windowsOf, type Quantity, type Window } from './text.ts'

export interface LexicalOptions {
  /** Share of the fact's weighted content words a passage must hold to cover it. */
  cover: number
  /** Taken off a passage's share for each sentence past the first. */
  spread: number
  /** Require amounts in the fact to agree with one in the passage: none, those with a unit, or all. */
  numbers: 'none' | 'units' | 'all'
  /** The lower share needed when the fact has an amount with a unit and the passage agrees with all of them. */
  coverWithNumbers: number
  /** A passage with the opposite of a fact word (and not the word) cannot cover it. */
  opposites: boolean
  /** Require the fact's rarest content words (by weight in this draft), this many of them. */
  keys: number
  /** A "not" in the fact needs one in the passage. */
  polarity: boolean
  /** Flag a contradiction when a passage this close disagrees on an amount; Infinity for never. */
  contradict: number
}

export const LEXICAL: LexicalOptions = { cover: 0.35, coverWithNumbers: 0.35, spread: 0, numbers: 'units', opposites: false, keys: 0, polarity: false, contradict: Infinity }

export interface Prepared {
  sentences: string[]
  windows: (Window & { stems: Set<string>; all: Set<string>; qs: Quantity[]; neg: boolean })[]
  weight: (stem: string) => number
}

/** Work done once per draft. */
export function prepare(text: string): Prepared {
  const sentences = splitSentences(text)
  const sentStems = sentences.map((s) => new Set(contentStems(s)))
  const df = new Map<string, number>()
  for (const set of sentStems) for (const s of set) df.set(s, (df.get(s) ?? 0) + 1)
  const n = sentences.length
  // A word in most of the draft's sentences (the topic) says little; one in a single sentence says a lot.
  const weight = (stem: string) => Math.log(1 + (n + 1) / ((df.get(stem) ?? 0) + 0.5))
  const windows = windowsOf(sentences, 3).map((w) => ({
    ...w,
    stems: new Set(w.at.flatMap((j) => [...sentStems[j]])),
    all: allStems(w.text),
    qs: quantities(w.text),
    neg: hasNegation(w.text),
  }))
  return { sentences, windows, weight }
}

export interface Verdict {
  label: Label
  where?: number[]
  score: number
  why: string
}

export function judge(p: Prepared, fact: Fact, o: LexicalOptions): Verdict {
  const stems = [...new Set(contentStems(fact.text))]
  const total = stems.reduce((s, x) => s + p.weight(x), 0)
  const fq = quantities(fact.text).filter((q) => o.numbers === 'all' || (o.numbers === 'units' && q.dim !== 'count'))
  const unitAmounts = fq.some((q) => q.dim !== 'count')
  const fall = allStems(fact.text)
  const fneg = hasNegation(fact.text)
  const keys = [...stems].sort((a, b) => p.weight(b) - p.weight(a) || a.localeCompare(b)).slice(0, o.keys)
  let best: { score: number; w: Prepared['windows'][number] } | null = null
  let clash: { score: number; w: Prepared['windows'][number] } | null = null
  for (const w of p.windows) {
    if (!total) break
    const share = stems.reduce((s, x) => s + (w.stems.has(x) ? p.weight(x) : 0), 0) / total
    const score = share - o.spread * (w.at.length - 1)
    const numbersOk = fq.every((f) => w.qs.some((q) => agrees(f, q)))
    const numbersClash = fq.some((f) => w.qs.some((q) => q.dim === f.dim) && !w.qs.some((q) => agrees(f, q)))
    if (numbersClash && score >= o.contradict && (!clash || score > clash.score)) clash = { score, w }
    if (o.numbers !== 'none' && !numbersOk) continue
    if (o.opposites && oppositeIn(fall, w.all)) continue
    if (o.polarity && fneg && !w.neg) continue
    if (!keys.every((k) => w.stems.has(k))) continue
    if (!best || score > best.score) best = { score, w }
  }
  const need = o.cover === Infinity ? Infinity : unitAmounts && o.numbers !== 'none' ? Math.min(o.cover, o.coverWithNumbers) : o.cover
  if (best && best.score >= need) return { label: 'covered', where: best.w.at, score: best.score, why: `share ${best.score.toFixed(2)}` }
  if (clash) return { label: 'contradicted', where: clash.w.at, score: clash.score, why: `amount differs at share ${clash.score.toFixed(2)}` }
  return { label: 'missing', where: best?.w.at, score: best?.score ?? 0, why: `best share ${(best?.score ?? 0).toFixed(2)}` }
}
