import type { Weights } from '@openoptimize/scorer'
import type { ScoreSplit } from './types'

export const DEFAULT_SPLIT: ScoreSplit = { coverage: 65, usage: 10, structure: 25 }

export const SCORE_PARTS = [
  {
    id: 'coverage',
    name: 'Coverage',
    shade: 1,
    text: "How many of the brief's terms the draft uses, weighted by how much each term matters. The first uses of a term earn the most.",
  },
  {
    id: 'usage',
    name: 'Usage',
    shade: 0.6,
    text: 'How many terms sit inside their target range. Below or above the range earns half.',
  },
  {
    id: 'structure',
    name: 'Structure',
    shade: 0.32,
    text: 'Simple checks on the page: the keyword in the title and opening, brief terms in subheadings, and subheadings, paragraphs and images in the range the ranking pages use. In briefs built since version 0.6, also the keyword in the SEO title and meta description, and the length of each.',
  },
] as const

export type PartId = (typeof SCORE_PARTS)[number]['id']

export type ScorePreset = {
  id: string
  name: string
  split: ScoreSplit
  note: string
}

/** Named splits documented in docs/decisions/0038-workspace-score-split.md. */
export const SCORE_PRESETS: readonly ScorePreset[] = [
  {
    id: 'default',
    name: 'Default',
    split: { coverage: 65, usage: 10, structure: 25 },
    note: 'Coverage, usage and structure checks, including SEO title and meta description.',
  },
  {
    id: 'no-structure',
    name: 'No structure',
    split: { coverage: 85, usage: 15, structure: 0 },
    note: 'Terms and their target ranges only. Structure checks carry no weight.',
  },
  {
    id: 'coverage-only',
    name: 'Coverage only',
    split: { coverage: 100, usage: 0, structure: 0 },
    note: "Only whether the draft covers the brief's terms. Range limits and structure checks carry no weight.",
  },
  {
    id: 'no-usage',
    name: 'No usage penalty',
    split: { coverage: 75, usage: 0, structure: 25 },
    note: 'Coverage and structure checks, without docking points when a term sits outside its range.',
  },
]

export function splitFromWeights(w: Weights): ScoreSplit {
  return {
    coverage: Math.round(w.coverage * 100),
    usage: Math.round(w.usage * 100),
    structure: Math.round(w.structure * 100),
  }
}

export function weightsFromSplit(s: ScoreSplit): Weights {
  return {
    coverage: s.coverage / 100,
    usage: s.usage / 100,
    structure: s.structure / 100,
  }
}

export function sameSplit(a: ScoreSplit, b: ScoreSplit): boolean {
  return a.coverage === b.coverage && a.usage === b.usage && a.structure === b.structure
}

export function isDefaultSplit(s: ScoreSplit): boolean {
  return sameSplit(s, DEFAULT_SPLIT)
}

export function isCustomWeights(w: Weights | null | undefined): boolean {
  if (!w) return false
  return !isDefaultSplit(splitFromWeights(w))
}

export function matchingPreset(s: ScoreSplit): ScorePreset | null {
  return SCORE_PRESETS.find((p) => sameSplit(p.split, s)) ?? null
}

export function formatSplit(w: Weights | ScoreSplit): string {
  const s = w.coverage <= 1 && w.usage <= 1 && w.structure <= 1 && w.coverage + w.usage + w.structure <= 1.01
    ? splitFromWeights(w)
    : w
  return `Coverage ${s.coverage}%, usage ${s.usage}%, structure ${s.structure}%`
}

export function shortSplit(s: ScoreSplit): string {
  return `${s.coverage} / ${s.usage} / ${s.structure}`
}
