import assert from 'node:assert/strict'
import { test } from 'node:test'
import { splitSentences } from '../m2/text.ts'
import type { Ticks, Trial } from './drafts.ts'
import { agreement, correlation, type Judged } from './judged.ts'
import { score, total, type PartId, type Score } from './score.ts'

type Blocks = Trial['blocks']
function draft(blocks: Blocks, facts: [string, number][], questions: string[] = []): Trial {
  const text = blocks.map((b) => b.text).join('\n')
  return {
    id: 'x', keyword: 'how long to boil eggs', kind: 'page', text, labels: {}, questions, blocks,
    facts: facts.map(([t], i) => ({ id: `f${i}`, text: t })),
    backing: Object.fromEntries(facts.map(([, n], i) => [`f${i}`, n])),
    sentences: splitSentences(text),
    blockOf: blocks.flatMap((b, i) => splitSentences(b.text).map(() => i)),
  } as unknown as Trial
}
const covered = (at: Record<string, number>): Ticks => Object.fromEntries(Object.entries(at).map(([f, s]) => [f, { label: 'covered' as const, at: [s] }]))
const share = (s: Score, id: PartId) => s.parts.find((p) => p.id === id)!.share
const near = (a: number | null, b: number) => assert.ok(a !== null && Math.abs(a - b) < 1e-9, `${a} is not ${b}`)

const page: Blocks = [
  { type: 'h1', text: 'Boiling eggs' },
  { type: 'p', text: 'Boil the eggs for 10 minutes.' },
  { type: 'h2', text: 'How long to boil eggs for salad' },
  { type: 'p', text: 'Cool them in iced water.' },
  { type: 'h2', text: 'Our story?' },
  { type: 'p', text: 'We like breakfast a lot.' },
]
const facts: [string, number][] = [['Boil eggs for 10 minutes', 6], ['Cool eggs in iced water', 2]]

test('a fact weighs as much as the answers behind it, up to four, and a contradiction earns nothing', () => {
  near(share(score(draft(page, facts), covered({ f0: 1 })), 'facts'), 4 / 6)
  near(share(score(draft(page, facts), { f0: { label: 'contradicted', at: [1] } }), 'facts'), 0)
})

test('a passage must name the subject when its fact does', () => {
  near(share(score(draft(page, facts), covered({ f0: 1, f1: 3 })), 'standsAlone'), 0.5)
})

test('one ticked fact cannot earn full marks: the share is out of half the facts', () => {
  const four = [...facts, ['Salt the water', 1], ['Peel under a tap', 1]] as [string, number][]
  const s = score(draft(page, four), covered({ f0: 1 }))
  near(share(s, 'standsAlone'), 0.5)
  near(s.parts.find((p) => p.id === 'standsAlone')!.plain, 1)
})

test('a question mark alone matched a heading by the first rules, and does not by the frozen ones', () => {
  const odd: Blocks = [page[0], page[1], page[4], page[5], { type: 'h2', text: 'Who are we?' }, page[5]]
  near(share(score(draft(odd, facts), {}, undefined, undefined, 'first'), 'headings'), 1)
  near(share(score(draft(odd, facts), {}), 'headings'), 0)
  near(share(score(draft(page, facts), {}), 'headings'), 1)
})

test('sections count the words under a subheading, and one subheading is not sections', () => {
  near(share(score(draft(page, facts), {}), 'sections'), 10 / 16)
  near(share(score(draft(page.slice(0, 4), facts), {}), 'sections'), 0)
})

test('a part with nothing to measure passes its points on, and short passages carry none', () => {
  const s = score(draft(page, [['Cool eggs in iced water', 2], ['Peel eggs under a tap', 2]]), covered({ f0: 1 }))
  assert.equal(share(s, 'specifics'), null)
  near(s.groups.citability, 1)
  assert.equal(s.parts.find((p) => p.id === 'short')!.points, 0)
})

test('nothing ticked is measured as nothing, and a group with no weight adds nothing', () => {
  const none = score(draft(page, facts), {})
  assert.deepEqual([none.groups.coverage, none.groups.citability], [0, 0])
  const s = score(draft(page, facts), covered({ f0: 1 }))
  assert.equal(total(s.parts, { coverage: 100, structure: 0, citability: 0 }).total, 67)
  assert.ok(total(s.parts, { coverage: 100, structure: 0, citability: 0 }).groups.structure > 0)
})

test('only pairs the judges agree on are counted, and a tie is half', () => {
  const items = ['a', 'b', 'c'].map((id) => ({ id, keyword: 'k' }))
  const at = (...place: number[]): Judged => ({ grade: 5, each: [5, 5], place })
  const j = { a: at(0, 0), b: at(1, 2), c: at(2, 1) }
  assert.deepEqual(agreement(items, j, (id) => ({ a: 9, b: 9, c: 1 })[id]!), { right: 1.5, pairs: 2, all: 3 })
})

test('rank correlation', () => {
  near(correlation([1, 2, 3], [10, 20, 90]), 1)
  near(correlation([1, 2, 3], [3, 2, 1]), -1)
})
