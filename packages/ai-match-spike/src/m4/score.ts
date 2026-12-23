// Scores one or more models' answers against the labels (#206).
//   score.ts practice|final ANSWERS.json...
import fs from 'node:fs'
import { metrics, type Case, type Label } from '../m2/cases.ts'
import { drafts, type Part } from './cases.ts'

export interface Answer {
  draft: string
  cost: number
  seconds: number
  error: string | null
  labels: Record<string, { label: Label; at: number[]; unread?: true }>
}

/** Every fact of every draft that was asked about, with the model's answer. */
export function casesOf(part: Part, answers: Answer[]): Case[] {
  const got = new Map<string, Record<string, { label: Label; at: number[] }>>()
  for (const a of answers) got.set(a.draft, { ...got.get(a.draft), ...a.labels })
  return drafts(part).flatMap((d) => {
    const mine = got.get(d.id)
    if (!mine) return []
    return d.facts.map((f): Case => {
      const truth = d.labels[f.id]
      if (!truth || !mine[f.id]) throw new Error(`${d.id} ${f.id}: no ${truth ? 'answer' : 'label'}`)
      return { draft: d.id, set: d.set, keyword: d.keyword, kind: d.kind, half: d.half, fact: f.id, truth: truth.label, at: truth.at, got: mine[f.id].label, where: mine[f.id].at }
    })
  })
}

/** Each draft's share covered by the model less the true share, in points. */
export function misses(cases: Case[]): number[] {
  return [...new Set(cases.map((c) => c.draft))].map((id) => {
    const mine = cases.filter((c) => c.draft === id)
    return (100 * (mine.filter((c) => c.got === 'covered').length - mine.filter((c) => c.truth === 'covered').length)) / mine.length
  })
}

const mean = (x: number[]) => x.reduce((a, b) => a + b, 0) / (x.length || 1)

export function summary(cases: Case[]) {
  const m = metrics(cases)
  const miss = misses(cases)
  const contradicted = cases.filter((c) => c.truth === 'contradicted')
  const asCovered = contradicted.filter((c) => c.got === 'covered').length
  const size = mean(miss.map(Math.abs))
  return {
    ...m, drafts: miss.length, miss: size, bias: mean(miss), contradicted: contradicted.length, asCovered,
    // The mark in docs/methodology/ai-match-spike-4.md.
    passes: m.precision >= 0.8 && m.recall >= 0.8 && size <= 10 && asCovered <= contradicted.length / 10,
  }
}

const pct = (x: number) => (100 * x).toFixed(0)

if (import.meta.url === `file://${process.argv[1]}`) {
  const [part, ...files] = process.argv.slice(2) as [Part, ...string[]]
  for (const file of files) {
    const answers: Answer[] = JSON.parse(fs.readFileSync(file, 'utf8'))
    const all = casesOf(part, answers)
    // Part of a run can pass by luck, so it gets no verdict. Nor does one with facts the model never answered.
    const answered = new Set(answers.map((a) => a.draft))
    const absent = drafts(part).filter((d) => !answered.has(d.id)).length
    const unread = answers.flatMap((a) => Object.values(a.labels)).filter((l) => l.unread).length
    console.log(file.split('/').pop() + (absent || unread ? `: INCOMPLETE, ${absent} drafts not asked about, ${unread} facts with no answer` : ''))
    const slices: [string, Case[]][] = [['all', all], ['pages', all.filter((c) => c.kind === 'page')], ['planted', all.filter((c) => c.kind === 'planted')]]
    for (const [name, cases] of slices) {
      const s = summary(cases)
      const verdict = name === 'planted' || absent || unread ? '' : s.passes ? 'PASS' : 'fail'
      console.log(`  ${name.padEnd(8)}${s.n} facts, precision ${pct(s.precision)} (${s.tp}/${s.tp + s.fp}), recall ${pct(s.recall)} (${s.tp}/${s.tp + s.fn}), miss ${s.miss.toFixed(1)} (lean ${s.bias.toFixed(1)}), contradicted as covered ${s.asCovered}/${s.contradicted}, flags right ${s.flagsRight}/${s.flags} ${verdict}`)
    }
    const paid = answers.reduce((n, a) => n + a.cost, 0)
    console.log(`  US$${paid.toFixed(4)}, ${answers.length} requests, US$${(paid / new Set(all.map((c) => c.draft)).size).toFixed(4)} a draft`)
  }
}
