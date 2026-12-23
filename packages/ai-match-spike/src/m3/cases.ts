// The third test set (#206), loaded into spike 2's case format. Throwaway spike code.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { pageProblem, pageTexts } from '../pages.mjs'
import type { Draft, Fact, Label } from '../m2/cases.ts'
import { splitSentences } from '../m2/text.ts'

export type Half = 'tune' | 'held-out'
export const setDir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'set3')

export interface Settled {
  label: Label
  at: number[]
  /** What each labeller said, blind. */
  codex: Label
  claude: Label
  /** Which part of the rule settled a difference. */
  why?: string
}
/** Draft id ("keyword: page 1") to fact id to label. */
export type Labels = Record<string, Record<string, Settled>>

interface File {
  keyword: string
  facts: Fact[]
  pages: { url: string; sha256: string; fetched: string; sentences: number }[]
  planted: string | null
}

/** Every draft of one half, with its labels when they have been made. */
export function loadSet(half: Half, root = setDir): Draft[] {
  const dir = path.join(root, half)
  const files: File[] = fs.readdirSync(dir).filter((f) => f.endsWith('.json')).sort().map((f) => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')))
  const labelFile = path.join(root, `labels-${half}.json`)
  const labels: Labels = fs.existsSync(labelFile) ? JSON.parse(fs.readFileSync(labelFile, 'utf8')) : {}
  const pins = pageTexts(files.flatMap((f) => f.pages.map((p) => p.url)))
  return files.flatMap((f) => {
    const one = (kind: Draft['kind'], name: string, text: string): Draft => ({
      id: `${f.keyword}: ${name}`, set: 'real', keyword: f.keyword, kind, half: half === 'tune' ? 'tune' : 'check', text, facts: f.facts, labels: labels[`${f.keyword}: ${name}`] ?? {},
    })
    const pages = f.pages.map((p, i) => {
      const problem = pageProblem(p, pins[p.url])
      const text = pins[p.url]?.text
      if (problem || !text) throw new Error(`${p.url}: ${problem ?? 'no text'}`)
      if (splitSentences(text).length !== p.sentences) throw new Error(`${p.url}: sentence count has changed`)
      return one('page', `page ${i + 1}`, text)
    })
    return f.planted ? [...pages, one('planted', 'planted', f.planted)] : pages
  })
}
