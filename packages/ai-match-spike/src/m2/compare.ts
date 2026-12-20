// Spike 2 (#206): every method on the same cases, against the bar in
// docs/methodology/ai-match-spike-2.md. Settings below were chosen on the tuning half
// only (src/m2/tune.ts, saved as m2-tune.txt) and then frozen.
//
//   npm run m2
//
// Reads, when they exist: spike 1's own output (src/real.mjs with JSON_OUT, saved as
// .cache/ai-match-spike/spike1.json), each NLI model's candidates from src/m2/pairs.ts,
// and the advice-only LLM judge's labels in m2-judge/. Without them only the methods
// that need no model run. SPIKE1, BASE, LARGE and JUDGE override the paths.
import fs from 'node:fs'
import path from 'node:path'
import { checkOutputPath, loadDrafts, metrics, passes, type Case, type Draft, type Label, type Metrics } from './cases.ts'
import { judge, LEXICAL, prepare, type LexicalOptions } from './lexical.ts'
import { apply, NO_FLAGS, SPIKE1, type RuleOptions } from './rules.ts'
import { spikeCache } from './models.ts'
import { pairsFile } from './pairs.ts'
import { fileURLToPath } from 'node:url'
import { decideWithFloor } from '../match.mjs'
import { judgeInput, sha, type JudgeEntry } from './judge-prep.ts'
import type { Scored } from './pairs.ts'
import { quantities, splitSentences } from './text.ts'

// Each is the top setting of its family in m2-tune.txt (ties go to the first in grid order).
/** Words only: normalised and stemmed, weighted by rarity in the draft. */
export const WORDS: LexicalOptions = { ...LEXICAL, cover: 0.4, numbers: 'none', opposites: false, polarity: false }
/** Words, plus amounts that must agree, opposites and "not". */
export const WORDS_AMOUNTS: LexicalOptions = { ...LEXICAL, cover: 0.35, coverWithNumbers: 0.2, numbers: 'all', opposites: true, polarity: true }
/** Embedding similarity alone (bge-small), amounts must agree. */
export const EMBED_ONLY = { sim: 0.75 }
/** Words and amounts, or a confident entailment; a contradicting passage cannot cover by words. */
export const HYBRID: RuleOptions = { entail: 0.9, cover: 0.6, coverWithNumbers: 0.25, veto: 0.1, numbers: true, opposites: true, ...NO_FLAGS }
/** The same with the large NLI model. */
export const HYBRID_LARGE: RuleOptions = { entail: 0.5, cover: 0.6, coverWithNumbers: 0.25, veto: 0.1, numbers: true, opposites: true, ...NO_FLAGS }

const { drafts, changed } = loadDrafts()
const hasUnits = (fact: string) => quantities(fact).some((q) => q.dim !== 'count')

function lexicalCases(o: LexicalOptions): Case[] {
  const out: Case[] = []
  for (const d of drafts) {
    const p = prepare(d.text)
    for (const f of d.facts) {
      const v = judge(p, f, o)
      out.push(caseOf(d, f, v.label, v.where, v.why))
    }
  }
  return out
}

const order = drafts.flatMap((d) => d.facts.map((f) => ({ d, f })))
const caseOf = (d: Draft, f: { id: string; text: string }, got: Label, where?: number[], why?: string): Case => {
  const l = d.labels[f.id]
  return { draft: d.id, set: d.set, keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: l.label, at: l.at, got, where, why }
}

type Pairs = (Scored & { hasUnits: boolean })[]
/** Saved candidates, checked case by case against the current drafts; labels and halves come from the fixtures. */
function readPairs(file: string): Pairs | null {
  if (!fs.existsSync(file)) return null
  const list: Scored[] = JSON.parse(fs.readFileSync(file, 'utf8'))
  if (list.length !== order.length) throw new Error(`${file} does not match the cases`)
  return list.map((s, i) => {
    const { d, f } = order[i]
    if (s.draft !== d.id || s.fact !== f.text || s.sentences !== splitSentences(d.text).length)
      throw new Error(`${file}: case ${i} is not ${d.id} / ${f.id}; run npm run m2:pairs again`)
    const l = d.labels[f.id]
    return { ...s, set: d.set, keyword: d.keyword, kind: d.kind, half: d.half, truth: l.label, at: l.at, hasUnits: hasUnits(f.text) }
  })
}

function embedOnly(scored: Pairs, sim: number): Case[] {
  return scored.map((s, i) => {
    const best = s.candidates.filter((c) => c.sim >= sim && (!s.hasUnits || c.numbersOk)).sort((a, b) => b.sim - a.sim)[0]
    return caseOf(order[i].d, order[i].f, best ? 'covered' : 'missing', best?.at)
  })
}

/**
 * The advice-only judge's labels. Each output is bound to its draft by the index (draft
 * id, sentence count, fact ids and the hash of the input it was given); an output that
 * leaves out a fact or cites a sentence the draft does not have is refused.
 */
function judgeCases(dir: string): Case[] | null {
  const index = path.join(dir, 'index.json')
  if (!fs.existsSync(index)) return null
  const list: JudgeEntry[] = JSON.parse(fs.readFileSync(index, 'utf8'))
  const real = drafts.filter((d) => d.set === 'real')
  if (list.length !== real.length) throw new Error('judge index does not match the real set')
  const out: Case[] = []
  list.forEach((entry, i) => {
    const d = real[i]
    const sentences = splitSentences(d.text)
    if (entry.draft !== d.id || entry.n !== sentences.length || entry.sha256 !== sha(judgeInput(sentences, d.facts)))
      throw new Error(`judge index ${entry.id} is not the input for ${d.id}`)
    const file = path.join(dir, 'out', `${entry.id}.json`)
    const got: Record<string, { label: Label; at: number[] }> = JSON.parse(fs.readFileSync(file, 'utf8')).labels
    for (const f of d.facts) {
      const g = got[f.id]
      if (!g || !['covered', 'contradicted', 'missing'].includes(g.label)) throw new Error(`${file}: no label for ${f.id}`)
      if (g.at.some((j) => !Number.isInteger(j) || j < 0 || j >= sentences.length)) throw new Error(`${file}: ${f.id} cites a sentence ${d.id} does not have`)
      out.push(caseOf(d, f, g.label, g.at))
    }
  })
  return out
}

interface Spike1Case {
  set: string
  keyword: string
  kind: string
  fact: string
  truth: Label
  pairs: { entailment: number; contradiction: number; sim: number }[]
}

const methods: [string, Case[], string][] = []
const base = readPairs(process.env.BASE ?? pairsFile('Xenova/nli-deberta-v3-base'))
const large = readPairs(process.env.LARGE ?? pairsFile('MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli'))
const spike1File = process.env.SPIKE1 ?? path.join(spikeCache, 'spike1.json')
if (fs.existsSync(spike1File)) {
  const s1: Spike1Case[] = JSON.parse(fs.readFileSync(spike1File, 'utf8'))
  const real = s1.filter((c) => c.set === 'real')
  // Spike 1 writes cases in the same draft and fact order as loadDrafts().
  const mine = order.filter(({ d }) => d.set === 'real')
  if (real.length !== mine.length) throw new Error('SPIKE1 does not match the real set')
  methods.push(['0. Spike 1 as run in #230', real.map((c, i) => {
    const { d, f } = mine[i]
    if (c.fact !== f.text || c.keyword !== d.keyword || c.kind !== d.kind || c.truth !== d.labels[f.id].label) throw new Error(`SPIKE1 case ${i} is not ${d.id} / ${f.id}`)
    return caseOf(d, f, decideWithFloor(c.pairs))
  }), 'model'])
}
if (base) methods.push(['1. Spike 1 models, wider retrieval', apply(base, SPIKE1), 'model'])
methods.push(['2. Words, normalised', lexicalCases(WORDS), 'deterministic'])
methods.push(['3. Words + amounts + opposites', lexicalCases(WORDS_AMOUNTS), 'deterministic'])
if (base) methods.push(['4. Embedding similarity only', embedOnly(base, EMBED_ONLY.sim), 'model'])
if (base) methods.push(['5. Hybrid, base NLI', apply(base, HYBRID), 'model'])
if (large) methods.push(['6. Hybrid, large NLI', apply(large, HYBRID_LARGE), 'model'])
const judged = judgeCases(process.env.JUDGE ?? path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'm2-judge'))
if (judged) methods.push(['7. LLM judge (advice only)', judged, 'advice only'])

const pct = (x: number) => (Number.isNaN(x) ? '–' : `${Math.round(100 * x)}%`)
const flags = (m: Metrics) => (m.flags ? `${m.flagsRight}/${m.flags}` : 'none')
const cell = (m: Metrics) => `${pct(m.precision)} / ${pct(m.recall)}`
const slices: [string, (c: Case) => boolean][] = [
  ['real, all', (c) => c.set === 'real'],
  ['real, pages', (c) => c.set === 'real' && c.kind === 'page'],
  ['real, planted', (c) => c.set === 'real' && c.kind === 'planted'],
  ['tune half, all', (c) => c.set === 'real' && c.half === 'tune'],
  ['tune half, pages', (c) => c.set === 'real' && c.half === 'tune' && c.kind === 'page'],
  ['check half, all', (c) => c.set === 'real' && c.half === 'check'],
  ['check half, pages', (c) => c.set === 'real' && c.half === 'check' && c.kind === 'page'],
  ['hand-written', (c) => c.set === 'hand-written'],
]

console.log('# Spike 2: covered precision / recall, and contradiction flags right / raised\n')
console.log(`| method | kind | ${slices.map(([n]) => n).join(' | ')} | passes the bar |`)
console.log(`|---|---|${slices.map(() => '---').join('|')}|---|`)
for (const [name, cases, kind] of methods) {
  if (!cases.length) continue
  const ms = slices.map(([, f]) => metrics(cases.filter(f)))
  const real = ms[0]
  const pages = ms[1]
  const checkAll = ms[5]
  const checkPages = ms[6]
  // The bar's columns: real all and pages, and both halves, all and pages. Planted alone is shown, not judged.
  const ok = [real, pages, ms[3], ms[4], checkAll, checkPages].every(passes)
  console.log(`| ${name} | ${kind} | ${ms.map((m) => (m.n ? cell(m) : '–')).join(' | ')} | ${ok ? 'yes' : 'no'} |`)
}
console.log('\nContradiction flags (right / raised), real set:')
for (const [name, cases] of methods) {
  if (!cases.length) continue
  const m = metrics(cases.filter((c) => c.set === 'real'))
  const p = metrics(cases.filter((c) => c.set === 'real' && c.kind === 'page'))
  console.log(`- ${name}: all ${flags(m)}, pages ${flags(p)}`)
}
if (changed.length) console.log(`\nPages left out because their text changed:\n${changed.map((c) => `- ${c}`).join('\n')}`)

// Fact text comes from AI answers; keep it out of the repository with the rest.
if (process.env.JSON_OUT)
  fs.writeFileSync(
    checkOutputPath(process.env.JSON_OUT),
    JSON.stringify(
      methods.filter(([, c]) => c.length).map(([name, cases, kind]) => ({
        name, kind,
        // Sentence numbers only: page text stays in the git-ignored cache.
        cases: cases.map(({ draft, set, keyword, kind: k, half, fact, truth, at, got, where }) => ({ draft, set, keyword, kind: k, half, fact, truth, at, got, where })),
      })),
    ),
  )
