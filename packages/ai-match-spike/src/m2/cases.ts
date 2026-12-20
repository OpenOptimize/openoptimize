// The test cases for spike 2: the #230 real-page set and the #209 hand-written set,
// loaded the same way src/real.mjs loads them. Throwaway spike code (#206).
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { pageProblem, pageTexts, safeCacheDir } from '../pages.mjs'
import { splitSentences } from './text.ts'

export type Label = 'covered' | 'contradicted' | 'missing'
export interface Fact {
  id: string
  text: string
}
export interface Draft {
  /** Keyword plus "page 1", "page 2" or "planted", unique across the sets. */
  id: string
  set: 'real' | 'hand-written'
  keyword: string
  kind: 'page' | 'planted'
  /** "tune" or "check": the keyword half a method may be tuned on, or the half it is checked on once. */
  half: 'tune' | 'check'
  text: string
  facts: Fact[]
  labels: Record<string, { label: Label; at: number[] }>
}

const here = path.dirname(fileURLToPath(import.meta.url))

interface HandFixture {
  keyword: string
  facts: { id: string; text: string }[]
  drafts: Record<string, { text: string; labels: Record<string, Label> }>
}
interface RealFixture {
  keyword: string
  facts: { id: string; text: string }[]
  pages: { url: string; sha256: string; fetched: string; sentences: number; labels: Draft['labels'] }[]
  planted: { text: string; labels: Draft['labels'] }
}

function readDir<T>(dir: string): T[] {
  return fs
    .readdirSync(dir)
    .filter((f) => f.endsWith('.json'))
    .sort()
    .map((f) => ({ file: f, ...JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')) }))
}

/**
 * Keywords in file order, alternating: the 1st, 3rd, 5th, 7th and 9th are the tuning
 * half, the rest the check half. Fixed before any method was run.
 */
export function halfOf(index: number): 'tune' | 'check' {
  return index % 2 === 0 ? 'tune' : 'check'
}

export function loadDrafts(): { drafts: Draft[]; changed: string[] } {
  const drafts: Draft[] = []
  const hand = readDir<HandFixture>(path.join(here, '..', '..', 'fixtures'))
  hand.forEach((fx, i) => {
    for (const [kind, d] of Object.entries(fx.drafts))
      drafts.push({
        id: `hand-written: ${fx.keyword}: ${kind}`,
        set: 'hand-written', keyword: fx.keyword, kind: kind as Draft['kind'], half: halfOf(i), text: d.text, facts: fx.facts,
        labels: Object.fromEntries(Object.entries(d.labels).map(([id, label]) => [id, { label, at: [] }])),
      })
  })
  const real = readDir<RealFixture>(path.join(here, '..', '..', 'real'))
  const pins = pageTexts(real.flatMap((fx) => fx.pages.map((p) => p.url)))
  const changed: string[] = []
  real.forEach((fx, i) => {
    for (const [r, page] of fx.pages.entries()) {
      const pin = pins[page.url]
      const problem = pageProblem(page, pin)
      if (problem || !pin?.text) {
        changed.push(`${page.url}: ${problem ?? 'no text'}`)
        continue
      }
      const n = splitSentences(pin.text).length
      if (n !== page.sentences) throw new Error(`${page.url}: ${n} sentences, labels written for ${page.sentences}`)
      drafts.push({ id: `${fx.keyword}: page ${r + 1}`, set: 'real', keyword: fx.keyword, kind: 'page', half: halfOf(i), text: pin.text, facts: fx.facts, labels: page.labels })
    }
    drafts.push({ id: `${fx.keyword}: planted`, set: 'real', keyword: fx.keyword, kind: 'planted', half: halfOf(i), text: fx.planted.text, facts: fx.facts, labels: fx.planted.labels })
  })
  return { drafts, changed }
}

/** One fact against one draft, with the method's answer. */
export interface Case {
  draft: string
  set: Draft['set']
  keyword: string
  kind: Draft['kind']
  half: Draft['half']
  fact: string
  truth: Label
  at: number[]
  got: Label
  /** Sentence numbers the method pointed at, when it found any. */
  where?: number[]
  why?: string
}

export interface Metrics {
  n: number
  accuracy: number
  /** Covered against not covered. */
  tp: number
  fp: number
  fn: number
  precision: number
  recall: number
  /** Contradiction flags raised and how many were right. */
  flags: number
  flagsRight: number
  contradictions: number
}

export function metrics(cases: Case[]): Metrics {
  const tp = cases.filter((c) => c.got === 'covered' && c.truth === 'covered').length
  const fp = cases.filter((c) => c.got === 'covered' && c.truth !== 'covered').length
  const fn = cases.filter((c) => c.got !== 'covered' && c.truth === 'covered').length
  const flags = cases.filter((c) => c.got === 'contradicted').length
  const flagsRight = cases.filter((c) => c.got === 'contradicted' && c.truth === 'contradicted').length
  return {
    n: cases.length,
    accuracy: cases.filter((c) => c.got === c.truth).length / (cases.length || 1),
    tp, fp, fn,
    precision: tp + fp ? tp / (tp + fp) : NaN,
    recall: tp + fn ? tp / (tp + fn) : NaN,
    flags, flagsRight,
    contradictions: cases.filter((c) => c.truth === 'contradicted').length,
  }
}

/** The bar from docs/methodology/ai-match-spike-2.md, for one slice. */
export function passes(m: Metrics): boolean {
  const flagsOk = m.flags === 0 || m.flagsRight / m.flags >= 0.8
  return m.precision >= 0.9 && m.recall >= 0.8 && flagsOk
}

/** Output that may hold page text or fact text goes outside the repository, or under its .cache/. */
export function checkOutputPath(file: string): string {
  // Follow links on the nearest folder that exists, so a .cache/ link into the source tree is caught.
  let base = path.resolve(file)
  const rest: string[] = []
  while (!fs.existsSync(base)) {
    rest.unshift(path.basename(base))
    base = path.dirname(base)
  }
  const abs = path.join(fs.realpathSync(base), ...rest)
  // Any checkout above the path counts, not only this one: a worktree sits inside the main checkout.
  for (let dir = path.dirname(abs); dir !== path.dirname(dir); dir = path.dirname(dir))
    if (fs.existsSync(path.join(dir, '.git')) && !safeCacheDir(abs, dir))
      throw new Error(`${abs} is inside the repository at ${dir} but not under its .cache/: page text must not be committed`)
  if (!safeCacheDir(abs, fs.realpathSync(path.join(here, '..', '..', '..', '..')))) throw new Error(`${abs} is inside the repository but not under .cache/: page text must not be committed`)
  return abs
}
