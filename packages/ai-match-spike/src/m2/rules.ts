// Decision rules over the saved candidates (pairs.ts). Pure functions, so tuning is
// cheap and the same candidates always give the same label. Throwaway spike code (#206).
import type { Case, Label } from './cases.ts'
import type { Candidate, Scored } from './pairs.ts'

export interface RuleOptions {
  /** Entailment that makes a passage cover the fact; Infinity to never use entailment. */
  entail: number
  /** Word share that makes a passage cover the fact; Infinity to never use words. */
  cover: number
  /** The lower word share when the fact has amounts with units and the passage agrees with all. */
  coverWithNumbers: number
  /** A passage this contradicting cannot cover by words. */
  veto: number
  /** Require amounts with units to agree for any cover. */
  numbers: boolean
  /** A passage with a fact word's opposite cannot cover by words. */
  opposites: boolean
  /** Contradiction flag: contradiction score and bge similarity a passage must both reach; Infinity for never. */
  flag: number
  flagSim: number
}

export const NO_FLAGS = { flag: Infinity, flagSim: Infinity }

/** Spike 1's rule: entailment 0.5 covers, contradiction 0.5 flags. */
export const SPIKE1: RuleOptions = { entail: 0.5, cover: Infinity, coverWithNumbers: Infinity, veto: Infinity, numbers: false, opposites: false, flag: 0.5, flagSim: -Infinity }

export function decide(c: Candidate[], o: RuleOptions, hasUnits: boolean): { label: Label; where?: number[] } {
  const ok = (x: Candidate) => !o.numbers || x.numbersOk
  const byEntail = c.filter((x) => ok(x) && x.entailment >= o.entail).sort((a, b) => b.entailment - a.entailment)[0]
  if (byEntail) return { label: 'covered', where: byEntail.at }
  // Infinity turns the word branch off, amounts or not.
  const need = o.cover === Infinity ? Infinity : hasUnits && o.numbers ? Math.min(o.cover, o.coverWithNumbers) : o.cover
  const byWords = c
    .filter((x) => ok(x) && x.share >= need && x.contradiction < o.veto && !(o.opposites && x.opposite))
    .sort((a, b) => b.share - a.share)[0]
  if (byWords) return { label: 'covered', where: byWords.at }
  const flag = c.filter((x) => x.contradiction >= o.flag && x.sim >= o.flagSim).sort((a, b) => b.contradiction - a.contradiction)[0]
  if (flag) return { label: 'contradicted', where: flag.at }
  return { label: 'missing' }
}

export function apply(scored: (Scored & { hasUnits: boolean })[], o: RuleOptions): Case[] {
  return scored.map((s) => {
    const v = decide(s.candidates, o, s.hasUnits)
    return { draft: s.draft, set: s.set as Case['set'], keyword: s.keyword, kind: s.kind as Case['kind'], half: s.half as Case['half'], fact: s.fact, truth: s.truth as Label, at: s.at, got: v.label, where: v.where }
  })
}
