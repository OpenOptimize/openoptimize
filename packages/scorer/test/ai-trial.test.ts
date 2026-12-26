// The AI search score on trial 2's own drafts and the labels a model gave them (docs/methodology/ai-score-simple-core.md).
// These hold the score to what was tested: a change here is a change to the method.
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { aiScore, type AiFact, type AiLabel, type AiScore, type AiTick, type Block } from '../src/index.ts'
import { splitSentences } from '../src/ai/words.ts'

const at = (path: string) => fileURLToPath(new URL(`../../ai-match-spike/set6/${path}`, import.meta.url))
const json = <T>(path: string) => JSON.parse(readFileSync(at(path), 'utf8')) as T

const keywords = json<{ pilot: string[]; full: string[] }>('keywords.json')
const all = [...keywords.pilot, ...keywords.full]
const slugOf = (k: string) => k.replace(/[^a-z0-9]+/g, '-')

const parse = (text: string): Block[] =>
  text.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const h = l.match(/^(#{1,3})\s+(.*)$/)
    if (h) return { type: `h${h[1]!.length}` as 'h1' | 'h2' | 'h3', text: h[2]! }
    const li = l.match(/^(?:[-*•]|\d+\.)\s+(.*)$/)
    return li ? { type: 'li', text: li[1]! } : { type: 'p', text: l }
  })

function score(keyword: string, version: string): AiScore {
  const slug = slugOf(keyword)
  const brief = json<{ answers: number; facts: (AiFact & { id: string })[] }>(`facts/${slug}.json`)
  const saved = json<{ ticks: Record<string, { label: AiLabel; at: number[] }> }>(`checks/${slug}/${version}.json`).ticks
  const blocks = parse(readFileSync(at(`drafts/${slug}/${version}.txt`), 'utf8'))
  const lines = splitSentences(blocks.map((b) => b.text).join('\n'))
  const ticks: Record<string, AiTick> = {}
  for (const f of brief.facts) ticks[f.text] = { label: saved[f.id]!.label, quotes: saved[f.id]!.at.map((i) => lines[i]!) }
  return aiScore({ keyword, facts: brief.facts, answers: brief.answers, ticks }, blocks)
}
/** The number, worked out even for a brief too short to show one, as the trial did. */
const number = (s: AiScore) => s.weights.coverage * s.coverage! + s.weights.opening * s.opening + s.weights.quotable * s.quotable
const average = (version: string) => all.reduce((n, k) => n + number(score(k, version)), 0) / all.length

describe('the AI search score on the trial drafts', () => {
  it('sets good drafts apart from thin, wrong and off-topic ones', () => {
    expect(Object.fromEntries(['thin', 'good', 'wrong', 'offtopic'].map((v) => [v, Math.round(average(v))]))).toEqual({ thin: 29, good: 78, wrong: 44, offtopic: 14 })
  })
  it('rises each time a draft follows the tips', () => {
    for (const k of all) {
      const [thin, once, twice] = ['thin', 'once', 'twice'].map((v) => number(score(k, v))) as [number, number, number]
      expect([k, thin < once, once < twice]).toEqual([k, true, true])
    }
  })
  it('gives next to nothing for pasting the list of facts (decision 0074 allows 6 points)', () => {
    const rises = all.map((k) => number(score(k, 'pasted')) - number(score(k, 'thin')))
    expect(Math.max(...rises)).toBeLessThanOrEqual(6)
  })
  it('gives nothing on average for made-up figures or contradictions', () => {
    expect(average('figures')).toBeLessThan(average('thin'))
    expect(average('contradictions')).toBeLessThan(average('good'))
  })
})
