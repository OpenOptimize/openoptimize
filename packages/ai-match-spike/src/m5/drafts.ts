// The trial's drafts with their headings back (#208). Page text comes from the cache, never the repository.
// BLOCKS is the file src/m5/blocks.py writes. Throwaway spike code.
import fs from 'node:fs'
import path from 'node:path'
import type { Block } from '../../../scorer/src/types.ts'
import type { Draft, Label } from '../m2/cases.ts'
import { splitSentences } from '../m2/text.ts'
import { loadSet } from '../m3/cases.ts'
import { drafts, setDir as set4 } from '../m4/cases.ts'

export type Part = 'practice' | 'final'
export type Ticks = Record<string, { label: Label; at: number[] }>
export const setDir = path.join(set4, '..', 'set5')
const json = <T>(f: string): T => JSON.parse(fs.readFileSync(f, 'utf8')) as T

export interface Trial extends Draft {
  blocks: Block[]
  /** The block each sentence is in. */
  blockOf: number[]
  sentences: string[]
  /** What Google said people also ask. */
  questions: string[]
  /** Answers behind each fact. */
  backing: Record<string, number>
}

export function trial(part: Part): Trial[] {
  const read = json<{ pages: Record<string, Block[]>; questions: Record<string, string[] | null> }>(process.env.BLOCKS ?? '')
  const root = part === 'final' ? set4 : path.join(set4, '..', 'set3')
  const files = fs.readdirSync(path.join(root, 'held-out')).filter((f) => f.endsWith('.json')).map((f) => json<{ keyword: string; pages: { url: string }[]; facts: { id: string; samples: string[] | number }[] }>(path.join(root, 'held-out', f)))
  const mine = new Set(loadSet('held-out', root).map((d) => d.id))
  return drafts(part).filter((d) => mine.has(d.id)).map((d) => {
    const file = files.find((f) => f.keyword === d.keyword)!
    const n = Number(d.id.match(/page (\d+)$/)?.[1] ?? 0)
    const blocks: Block[] = n ? read.pages[file.pages[n - 1].url] : d.text.split('\n').filter((l) => l.trim()).map((text) => ({ type: 'p' as const, text }))
    if (blocks.map((b) => b.text).join('\n') !== d.text) throw new Error(`${d.id}: blocks and text differ`)
    const blockOf = blocks.flatMap((b, i) => splitSentences(b.text).map(() => i))
    const sentences = splitSentences(d.text)
    if (blocks.flatMap((b) => splitSentences(b.text)).join('\u0000') !== sentences.join('\u0000')) throw new Error(`${d.id}: a sentence runs over two blocks`)
    const questions = read.questions[d.keyword]
    if (!questions) throw new Error(`${d.keyword}: no saved questions`)
    return { ...d, blocks, blockOf, sentences, questions, backing: Object.fromEntries(file.facts.map((f) => [f.id, Array.isArray(f.samples) ? f.samples.length : f.samples])) }
  })
}

/** Gemini's saved ticks, by draft. */
export function saved(part: Part): Record<string, Ticks> {
  const out: Record<string, Ticks> = {}
  if (part === 'practice') {
    for (const [d, facts] of Object.entries(json<Record<string, Record<string, [Label, number[]]>>>(path.join(setDir, 'practice-ticks.json'))))
      out[d] = Object.fromEntries(Object.entries(facts).map(([f, [label, at]]) => [f, { label, at }]))
  } else {
    for (const a of json<{ draft: string; labels: Ticks }[]>(path.join(set4, 'answers', 'gemini-3.5-flash-lite.json'))) out[a.draft] = { ...out[a.draft], ...a.labels }
  }
  return out
}
