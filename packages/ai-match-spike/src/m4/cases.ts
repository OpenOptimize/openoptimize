// Spike 4's drafts (#206): the 17 keywords of spike 3 for practice, five new ones for the final check.
import fs from 'node:fs'
import path from 'node:path'
import type { Draft } from '../m2/cases.ts'
import { loadSet, setDir as set3, type Labels } from '../m3/cases.ts'

export type Part = 'practice' | 'final'
export const setDir = path.join(set3, '..', 'set4')
const read = <T>(name: string, none: T): T => {
  const f = path.join(setDir, name)
  return fs.existsSync(f) ? (JSON.parse(fs.readFileSync(f, 'utf8')) as T) : none
}

/** The drafts with the facts too vague to check left out, and the practice labels moved to the second rule. */
export function drafts(part: Part): Draft[] {
  const vague = read<Record<string, string[]>>('vague.json', {})
  const changed = read<Labels>('labels-practice-changes.json', {})
  const all = part === 'final' ? loadSet('held-out', setDir) : [...loadSet('tune'), ...loadSet('held-out')]
  return all.map((d) => ({
    ...d,
    facts: d.facts.filter((f) => !vague[d.keyword]?.includes(f.id)),
    labels: { ...d.labels, ...changed[d.id] },
  }))
}
