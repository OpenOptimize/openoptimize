// The "simple core" score (#208): Coverage 80, Answer up front 20. The rules are in docs/methodology/ai-score-simple-core.md.
// A model says which sentences state a fact and answers three questions about the opening. All sums are here.
import { splitSentences } from '../m2/text.ts'
import type { Point } from './facts.ts'
import { POINTS, QUESTIONS, type Asked } from './opening.ts'

export interface Tick { label: 'covered' | 'contradicted' | 'missing'; at: number[] }
export type State = 'covered' | 'contradicted' | 'copied' | 'missing'
export interface Weights { coverage: number; upFront: number }
export const DEFAULT: Weights = { coverage: 80, upFront: 20 }
/** This many facts pasted word for word, and none of the pasted ones count. */
export const COPIED = 3
const SHORT = 5
/** A brief needs this many points, and this many that answer the question, before a score is shown. */
export const MIN_POINTS = 8
export const MIN_DIRECT = 2

const plain = (s: string) => ` ${s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()} `

/** Facts whose whole wording stands in the draft. Facts under five words can match by chance. */
export function pasted(text: string, points: Point[]): Set<string> {
  const lines = splitSentences(text).map(plain)
  const found = points.flatMap((p) => p.facts).filter((f) => plain(f.text).trim().split(' ').length >= SHORT && lines.join('').replace(/ {2}/g, ' ').includes(plain(f.text)))
  return new Set(found.length >= COPIED ? found.map((f) => f.id) : [])
}

export function states(text: string, points: Point[], ticks: Record<string, Tick>, guard = true): State[] {
  const copies = guard ? pasted(text, points) : new Set<string>()
  return points.map((p) => {
    const covered = p.facts.filter((f) => ticks[f.id]?.label === 'covered')
    if (covered.some((f) => !copies.has(f.id))) return 'covered'
    if (covered.length) return 'copied'
    return p.facts.some((f) => ticks[f.id]?.label === 'contradicted') ? 'contradicted' : 'missing'
  })
}

export interface Score { total: number; coverage: number; upFront: number }
export function score(points: Point[], state: State[], opening: Record<Asked, number | null>, w: Weights = DEFAULT): Score {
  const all = points.reduce((n, p) => n + p.weight, 0)
  const got = points.reduce((n, p, i) => n + (state[i] === 'covered' ? p.weight : 0), 0)
  const coverage = all ? got / all : 0
  const upFront = QUESTIONS.reduce((n, q) => n + (opening[q] === null ? 0 : POINTS[q]), 0) / 20
  return { total: Math.round(w.coverage * coverage + w.upFront * upFront), coverage, upFront }
}

export const shown = (points: Point[]): boolean => points.length >= MIN_POINTS && points.filter((p) => p.direct).length >= MIN_DIRECT
