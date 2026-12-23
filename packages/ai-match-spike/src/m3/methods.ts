// Every method of spike 3 as families of settings over the same cases. Throwaway spike code (#206).
import fs from 'node:fs'
import type { Case, Draft, Label } from '../m2/cases.ts'
import { judge, LEXICAL, prepare, type LexicalOptions } from '../m2/lexical.ts'
import type { Candidate, Pairs } from '../m2/pairs.ts'
import { apply, NO_FLAGS, SPIKE1 } from '../m2/rules.ts'

/** One case as score.py saved it. `f` is passages.ts's features, in its order. */
interface Passage {
  at: number[]
  sim: number
  f: [share: number, unitsAgree: number, allAgree: number, unitsClash: number, opposite: number, notDiffers: number]
  s: Record<string, number | [entailment: number, contradiction: number]>
}
interface ScoredCase {
  draft: string
  fact: string
  hasUnits: boolean
  hasAmounts: boolean
  candidates: Passage[]
  whole: Record<string, number>
}
export interface Row {
  family: string
  kind: 'deterministic' | 'local model' | 'advice only'
  setting: string
  cases: Case[]
}
const caseOf = (d: Draft, f: { id: string; text: string }, got: Label, where?: number[]): Case => {
  const l = d.labels[f.id]
  return { draft: d.id, set: 'real', keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: l.label, at: l.at, got, where }
}
const num = (x: number | [number, number]) => (typeof x === 'number' ? x : x[0])

export function loadScores(file: string, drafts: Draft[]): ScoredCase[] {
  const { cases }: { cases: ScoredCase[] } = JSON.parse(fs.readFileSync(file, 'utf8'))
  const order = drafts.flatMap((d) => d.facts.map((f) => `${d.id}/${f.id}`))
  if (order.length !== cases.length || cases.some((c, i) => `${c.draft}/${c.fact}` !== order[i])) throw new Error(`${file} was scored for other cases`)
  return cases
}

const steps = (from: number, to: number, by: number) => Array.from({ length: Math.round((to - from) / by) + 1 }, (_, i) => Number((from + i * by).toFixed(4)))
const HIGH = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.97, 0.98, 0.99, 0.995]

/** Every family's settings. `combined` is combine.py's probability for each case, in order. */
export function* rows(drafts: Draft[], scored: ScoredCase[], combined: number[] | null): Generator<Row> {
  const order = drafts.flatMap((d) => d.facts.map((f) => ({ d, f })))
  const by = (family: string, kind: Row['kind'], setting: object, decide: (c: ScoredCase, i: number) => Label | [Label, number[]]): Row => ({
    family, kind, setting: JSON.stringify(setting, (_, v) => (v === Infinity ? 'never' : v)),
    cases: scored.map((c, i) => {
      const v = decide(c, i)
      return typeof v === 'string' ? caseOf(order[i].d, order[i].f, v) : caseOf(order[i].d, order[i].f, v[0], v[1])
    }),
  })

  // 2 and 3: words, over every passage.
  const prepared = drafts.map((d) => ({ d, p: prepare(d.text) }))
  const words = (family: string, o: LexicalOptions): Row => ({
    family, kind: 'deterministic', setting: JSON.stringify({ cover: o.cover, coverWithNumbers: o.coverWithNumbers, numbers: o.numbers, opposites: o.opposites }),
    cases: prepared.flatMap(({ d, p }) => d.facts.map((f) => { const v = judge(p, f, o); return caseOf(d, f, v.label, v.where) })),
  })
  for (const cover of [...steps(0.25, 0.95, 0.05), 1]) {
    yield words('2. Words', { ...LEXICAL, cover, numbers: 'none' })
    for (const coverWithNumbers of [0.2, 0.3, 0.4, 0.5, 0.6])
      for (const numbers of ['units', 'all'] as const)
        for (const opposites of [false, true]) yield words('3. Words, amounts and opposites', { ...LEXICAL, cover, coverWithNumbers, numbers, opposites, polarity: true })
  }

  // 1, 5 and 6: spike 2's rules over an entailment model.
  const asPairs = (model: string): Pairs =>
    scored.map((c, i) => {
      const { d, f } = order[i]
      const candidates: Candidate[] = c.candidates.map((x) => {
        const s = x.s[model] as [number, number]
        return { at: x.at, share: x.f[0], sim: x.sim, numbersOk: !!x.f[1], opposite: !!x.f[4], entailment: s[0], contradiction: s[1] }
      })
      return { model, draft: d.id, textSha: '', set: 'real', keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: d.labels[f.id].label, at: d.labels[f.id].at, sentences: 0, candidates, hasUnits: c.hasUnits }
    })
  yield { family: '1. Spike 1 rule', kind: 'local model', setting: 'fixed', cases: apply(asPairs('nli-base'), SPIKE1) }
  for (const [family, model] of [['5. Words or base entailment', 'nli-base'], ['6. Words or large entailment', 'nli-large'], ['8. Words or large zero-shot entailment', 'zeroshot-large']]) {
    const pairs = asPairs(model)
    for (const entail of [0.5, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99, Infinity])
      for (const cover of [0.4, 0.5, 0.6, 0.7, 0.8, 0.9, Infinity])
        for (const coverWithNumbers of [0.2, 0.3, 0.4, 0.6])
          for (const veto of [0.1, 0.5, Infinity])
            for (const numbers of [false, true]) {
              const o = { entail, cover, coverWithNumbers, veto, numbers, opposites: true, ...NO_FLAGS }
              yield { family, kind: 'local model', setting: JSON.stringify({ entail, cover, coverWithNumbers, veto, numbers }, (_, v) => (v === Infinity ? 'never' : v)), cases: apply(pairs, o) }
            }
  }

  // 4 and the new single-score methods: the best passage past a line, amounts agreeing or not.
  const agree = (c: ScoredCase, x: Passage, amounts: string) => amounts === 'none' || (amounts === 'units' ? !c.hasUnits || !!x.f[1] : !c.hasAmounts || !!x.f[2])
  const single = (family: string, key: string | null, lines: number[]) =>
    lines.flatMap((line) => ['none', 'units', 'all'].map((amounts) =>
      by(family, 'local model', { line, amounts }, (c) => {
        const of = (x: Passage) => (key ? num(x.s[key]) : x.sim)
        const best = c.candidates.filter((x) => of(x) >= line && agree(c, x, amounts)).sort((a, b) => of(b) - of(a))[0]
        return best ? ['covered', best.at] : 'missing'
      })))
  yield* single('4. Embedding similarity', null, steps(0.6, 0.95, 0.025))
  yield* single('9. Reranker (bge-reranker-v2-m3)', 'reranker', [...HIGH, 0.999])
  for (const [n, name, key] of [['10', 'RoBERTa', 'minicheck-roberta'], ['11', 'DeBERTa', 'minicheck-deberta'], ['12', 'Flan-T5', 'minicheck-t5']]) {
    const family = `${n}. Fact checker (MiniCheck ${name})`
    yield* single(family, key, HIGH)
    for (const line of HIGH)
      for (const amounts of ['none', 'units', 'all'])
        yield by(family, 'local model', { line, amounts, reads: '300 words at a time' }, (c) => (c.whole[key] >= line && c.candidates.some((x) => agree(c, x, amounts)) ? 'covered' : 'missing'))
  }
  // 13: how many of the four checkers agree.
  for (const line of [0.5, 0.7, 0.9])
    for (const votes of [2, 3, 4])
      for (const amounts of ['none', 'units', 'all'])
        yield by('13. Vote of four checkers', 'local model', { line, votes, amounts }, (c) => {
          const n = ['nli-large', 'minicheck-roberta', 'minicheck-deberta', 'minicheck-t5'].filter((k) => c.candidates.some((x) => num(x.s[k]) >= line && agree(c, x, amounts))).length
          return n >= votes ? 'covered' : 'missing'
        })
  if (combined) for (const line of steps(0.3, 0.98, 0.02)) yield by('14. Trained mix of every score', 'local model', { line }, (_, i) => (combined[i] >= line ? 'covered' : 'missing'))
}

/** Contradiction flags on their own: a passage about the same thing that says otherwise. */
export function* flagRows(drafts: Draft[], scored: ScoredCase[]): Generator<Row> {
  const order = drafts.flatMap((d) => d.facts.map((f) => ({ d, f })))
  for (const model of ['nli-base', 'nli-large'])
    for (const line of [0.5, 0.8, 0.9, 0.95, 0.98, 0.99])
      for (const sim of [0, 0.6, 0.7, 0.75, 0.8, 0.85])
        for (const share of [0, 0.3, 0.5, 0.7])
          for (const clash of [false, true])
            for (const noCover of [0.5, Infinity])
              yield {
                family: 'Contradiction flags', kind: 'local model', setting: JSON.stringify({ model, line, sim, share, clash, noCover }, (_, v) => (v === Infinity ? 'never' : v)),
                cases: scored.map((c, i) => {
                  const s = (x: Passage) => x.s[model] as [number, number]
                  const hit = !c.candidates.some((x) => s(x)[0] >= noCover) && c.candidates.find((x) => s(x)[1] >= line && x.sim >= sim && x.f[0] >= share && (!clash || !!x.f[3]))
                  return hit ? caseOf(order[i].d, order[i].f, 'contradicted', hit.at) : caseOf(order[i].d, order[i].f, 'missing')
                }),
              }
}
