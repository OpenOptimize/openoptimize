// The three-group score from ticks and headings (#208). The rules are in docs/methodology/ai-score-trial.md.
// A model only says which sentences state which fact. Everything here is counting. Throwaway spike code.
import { isQuestion, readiness } from '../../../scorer/src/readiness.ts'
import { contentStems, quantities } from '../m2/text.ts'
import { prepare, ranked } from '../m4/closest.ts'
import type { Ticks, Trial } from './drafts.ts'

export type Group = 'coverage' | 'structure' | 'citability'
export type Weights = Record<Group, number>
export const DEFAULT: Weights = { coverage: 60, structure: 20, citability: 20 }
export const TOP_FACTS = 3
export const OPENING_WORDS = 100
export const SECTION_WORDS = 300
export const BLOCK_WORDS = 60
export const QUOTE_WORDS = 40
export const MOST_BACKING = 4
export const EARLY = 0.3
/** 'first' is what was written down before scoring; 'frozen' has the one round of fixes from the practice drafts. */
export type Rules = 'first' | 'frozen'
const POINTS_BACK = /^\W*(it|its|it['’]s|this|that|these|those|they|their|he|she|such|however|but|and|so|also|then|otherwise|instead)\b/i

export type PartId = 'facts' | 'upFront' | 'headings' | 'sections' | 'standsAlone' | 'short' | 'specifics'
export interface Part {
  id: PartId
  group: Group
  /** Points inside its group; a group's points are shared out over the parts that can be measured. */
  points: number
  /** 0 to 1, or null when there is nothing to measure. */
  share: number | null
  /** The same without the floor of half the facts, for the spread test. */
  plain: number | null
}
export interface Score {
  total: number
  groups: Record<Group, number>
  parts: Part[]
}

const words = (s: string) => s.split(/\s+/).filter(Boolean).length
const isHeading = (type: string) => /^h\d$/.test(type)
const over = (n: number, of: number) => (of ? n / of : 0)
const sum = (x: number[]) => x.reduce((a, b) => a + b, 0)
const seen = new WeakMap<Trial, ReturnType<typeof prepare>>()

export function parts(d: Trial, ticks: Ticks, facts = d.facts, rules: Rules = 'frozen'): Part[] {
  const p = seen.get(d) ?? prepare(d.text)
  seen.set(d, p)
  const weight = (id: string) => Math.min(d.backing[id], MOST_BACKING)
  const ticked = facts.filter((f) => ticks[f.id]?.label === 'covered')
  /** The sentence an engine would lift: of those the model named, the closest to the fact. */
  const passage = new Map(ticked.map((f) => {
    const at = ticks[f.id].at
    return [f.id, ranked(p, f).find((i) => at.includes(i)) ?? at[0]] as const
  }))

  let before = 0
  /** Words before each sentence, headings not counted. */
  const start = d.sentences.map((s, i) => {
    if (isHeading(d.blocks[d.blockOf[i]].type)) return Infinity
    const at = before
    before += words(s)
    return at
  })
  const floor = Math.max(ticked.length, facts.length / 2)
  const startsBefore = (id: string, n: number) => start[passage.get(id)!] < n
  // A stable sort, so facts with as many answers keep the brief's own order.
  const top = [...facts].sort((a, b) => d.backing[b.id] - d.backing[a.id]).slice(0, TOP_FACTS)
  const answers = over(top.filter((f) => passage.has(f.id) && startsBefore(f.id, OPENING_WORDS)).length, top.length)
  const opens = readiness({ checks: [] }, d.blocks).checks.find((c) => c.id === 'answer_first')!.pass
  const early = ticked.filter((f) => startsBefore(f.id, Math.max(OPENING_WORDS, EARLY * before))).length

  const subs = d.blocks.filter((b) => b.type === 'h2' || b.type === 'h3')
  const asked = [d.keyword, ...d.questions].map((q) => [...new Set(contentStems(q))]).filter((q) => q.length)
  const matches = subs.filter((b) => {
    const has = new Set(contentStems(b.text))
    return (rules === 'first' && isQuestion(b.text)) || asked.some((q) => q.filter((w) => has.has(w)).length >= q.length / 2)
  }).length

  const sections: number[] = []
  let loose = 0
  for (const b of d.blocks) {
    if (b.type === 'h2' || b.type === 'h3') sections.push(0)
    else if (isHeading(b.type)) continue
    else if (sections.length) sections[sections.length - 1] += words(b.text)
    else loose += words(b.text)
  }
  const tidy = subs.length < 2 ? 0 : over(sum(sections.filter((n) => n <= SECTION_WORDS)), loose + sum(sections))

  const subject = new Set(contentStems(d.keyword))
  const alone = ticked.filter((f) => {
    const s = d.sentences[passage.get(f.id)!]
    if (s === undefined || words(s) > QUOTE_WORDS || POINTS_BACK.test(s)) return false
    return !contentStems(f.text).some((w) => subject.has(w)) || contentStems(s).some((w) => subject.has(w))
  }).length
  const short = ticked.filter((f) => {
    const at = passage.get(f.id)
    return at !== undefined && words(d.blocks[d.blockOf[at]].text) <= BLOCK_WORDS
  }).length

  const wanted = over(facts.filter((f) => quantities(f.text).length).length, facts.length)
  const lines = d.sentences.filter((s, i) => !isHeading(d.blocks[d.blockOf[i]].type) && words(s) >= 4)
  const specific = wanted ? Math.min(1, over(lines.filter((s) => quantities(s).length).length, lines.length) / wanted) : null

  const exact = ticked.filter((f) => quantities(d.sentences[passage.get(f.id)!] ?? '').length).length
  const toTarget = (n: number, of: number) => (wanted ? Math.min(1, over(n, of) / wanted) : null)

  const part = (id: PartId, group: Group, points: number, share: number | null, plain = share): Part => ({ id, group, points, share, plain })
  const plain = (n: number) => (ticked.length ? n / ticked.length : null)
  const v1 = rules === 'first'
  return [
    part('facts', 'coverage', 60, over(sum(ticked.map((f) => weight(f.id))), sum(facts.map((f) => weight(f.id))))),
    v1 ? part('upFront', 'structure', 10, 0.7 * answers + 0.3 * Number(opens)) : part('upFront', 'structure', 10, over(early, floor), plain(early)),
    part('headings', 'structure', 6, subs.length ? Math.min(1, matches / Math.ceil(subs.length * (v1 ? 0.25 : 0.5))) : 0),
    part('sections', 'structure', 4, tidy),
    part('standsAlone', 'citability', 10, over(alone, floor), plain(alone)),
    part('short', 'citability', v1 ? 5 : 0, over(short, floor), plain(short)),
    v1 ? part('specifics', 'citability', 5, specific) : part('specifics', 'citability', 5, toTarget(exact, floor), ticked.length ? toTarget(exact, ticked.length) : null),
  ]
}

export function total(all: Part[], weights: Weights = DEFAULT): Score {
  const groups = {} as Record<Group, number>
  for (const g of ['coverage', 'structure', 'citability'] as const) {
    const mine = all.filter((p) => p.group === g && p.share !== null)
    groups[g] = over(sum(mine.map((p) => p.points * p.share!)), sum(mine.map((p) => p.points)))
  }
  return { total: Math.round(sum(Object.entries(groups).map(([g, s]) => s * weights[g as Group]))), groups, parts: all }
}

export const score = (d: Trial, ticks: Ticks, weights = DEFAULT, facts = d.facts, rules: Rules = 'frozen'): Score => total(parts(d, ticks, facts, rules), weights)
