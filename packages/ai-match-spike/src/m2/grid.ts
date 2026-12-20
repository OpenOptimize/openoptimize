// The settings grids that tune.ts and ceiling.ts search, so both search the same ones.
// Throwaway spike code (#206).
import fs from 'node:fs'
import { loadDrafts, type Case, type Draft } from './cases.ts'
import { judge, LEXICAL, prepare, type LexicalOptions } from './lexical.ts'
import { pairsFile, type Scored } from './pairs.ts'
import { apply, NO_FLAGS, type RuleOptions } from './rules.ts'
import { quantities, splitSentences } from './text.ts'

export interface Row {
  family: string
  label: string
  cases: Case[]
}

const { drafts } = loadDrafts()
export const real = drafts.filter((d) => d.set === 'real')
const order = real.flatMap((d) => d.facts.map((f) => ({ d, f })))
const hasUnits = (fact: string) => quantities(fact).some((q) => q.dim !== 'count')
const caseOf = (d: Draft, fact: { id: string; text: string }, got: Case['got']): Case => {
  const l = d.labels[fact.id]
  return { draft: d.id, set: 'real', keyword: d.keyword, kind: d.kind, half: d.half, fact: fact.text, truth: l.label, at: l.at, got }
}

export function lexicalRows(): Row[] {
  const prepared = real.map((d) => ({ d, p: prepare(d.text) }))
  const rows: Row[] = []
  const run = (family: string, o: LexicalOptions) =>
    rows.push({ family, label: JSON.stringify({ cover: o.cover, coverWithNumbers: o.coverWithNumbers, numbers: o.numbers, opposites: o.opposites }), cases: prepared.flatMap(({ d, p }) => d.facts.map((f) => caseOf(d, f, judge(p, f, o).label))) })
  for (const cover of [0.25, 0.3, 0.35, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]) {
    run('words', { ...LEXICAL, cover, numbers: 'none', opposites: false, polarity: false })
    for (const coverWithNumbers of [0.2, 0.25, 0.3, 0.4])
      for (const numbers of ['units', 'all'] as const)
        for (const opposites of [false, true]) run('words + amounts', { ...LEXICAL, cover, coverWithNumbers, numbers, opposites, polarity: true })
  }
  return rows
}

export type Pairs = (Scored & { hasUnits: boolean })[]
/** A model's saved candidates for the real set, checked against the current drafts. */
export function readPairs(model: string): Pairs | null {
  const file = pairsFile(model)
  if (!fs.existsSync(file)) return null
  const list: Scored[] = JSON.parse(fs.readFileSync(file, 'utf8')).filter((s: Scored) => s.set === 'real')
  if (list.length !== order.length) throw new Error(`${file} does not match the real set`)
  return list.map((s, i) => {
    const { d, f } = order[i]
    if (s.draft !== d.id || s.fact !== f.text || s.sentences !== splitSentences(d.text).length) throw new Error(`${file}: case ${i} is not ${d.id} / ${f.id}`)
    const l = d.labels[f.id]
    return { ...s, half: d.half, kind: d.kind, truth: l.label, at: l.at, hasUnits: hasUnits(f.text) }
  })
}

export function embedRows(scored: Pairs): Row[] {
  return [0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9].map((sim) => ({
    family: 'embedding only',
    label: JSON.stringify({ sim }),
    cases: scored.map((s, i) => caseOf(order[i].d, order[i].f, s.candidates.some((c) => c.sim >= sim && (!s.hasUnits || c.numbersOk)) ? 'covered' : 'missing')),
  }))
}

export function hybridRows(scored: Pairs, family: string): Row[] {
  const rows: Row[] = []
  for (const entail of [0.5, 0.7, 0.8, 0.9, 0.95, 0.98, Infinity])
    for (const cover of [0.3, 0.35, 0.4, 0.5, 0.6, 0.7, Infinity])
      for (const coverWithNumbers of [0.2, 0.25, 0.3])
        for (const veto of [0.1, 0.3, 0.5, 0.7, Infinity])
          for (const numbers of [false, true]) {
            const o: RuleOptions = { entail, cover, coverWithNumbers, veto, numbers, opposites: true, ...NO_FLAGS }
            rows.push({ family, label: JSON.stringify({ entail, cover, coverWithNumbers, veto, numbers }), cases: apply(scored, o) })
          }
  return rows
}

export const BASE_MODEL = 'Xenova/nli-deberta-v3-base'
export const LARGE_MODEL = 'MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli'

export function allRows(): Row[] {
  const rows = lexicalRows()
  const base = readPairs(BASE_MODEL)
  const large = readPairs(LARGE_MODEL)
  if (base) rows.push(...embedRows(base), ...hybridRows(base, 'hybrid, base NLI'))
  if (large) rows.push(...hybridRows(large, 'hybrid, large NLI'))
  return rows
}
