import assert from 'node:assert/strict'
import test from 'node:test'
import type { Draft } from '../m2/cases.ts'
import { MESSAGE, PROMPT, SYSTEM, pack } from './pack.ts'
import { summary } from './score.ts'
import { score, type Ticks } from './structure.ts'

const draft = (text: string, facts: { id: string; text: string; samples?: number }[]): Draft => ({
  id: 'k: planted', set: 'real', keyword: 'k', kind: 'planted', half: 'check', text, facts, labels: {},
})

test('no request goes over what DataForSEO takes, however long the sentences', () => {
  const long = Array.from({ length: 40 }, (_, i) => `Paint number ${i} dries in ${i} hours ${'and it dries slowly '.repeat(i % 30)}.`).join('\n')
  const facts = Array.from({ length: 9 }, (_, i) => ({ id: `fact-${i}`, text: `Paint ${i} dries in ${i} hours ${'when it is cold '.repeat(i * 3)}.` }))
  const out = pack(draft(long, facts), { per: 4, k: 10 })
  for (const r of out) {
    assert.ok(r.chain.length <= 10)
    for (const m of [...r.chain, r.system, r.prompt]) assert.ok(m.length <= MESSAGE)
  }
  assert.deepEqual(out.flatMap((r) => r.facts), facts.map((f) => f.id))
  assert.ok(SYSTEM.length <= MESSAGE && PROMPT.length <= MESSAGE)
})

test('the same draft always makes the same requests', () => {
  const d = draft('Paint dries in two hours. Wait a day before a second coat.', [{ id: 'a', text: 'Paint dries in 2 hours.' }])
  assert.deepEqual(pack(d, { per: 4, k: 10 }), pack(d, { per: 4, k: 10 }))
})

test('the score counts ticks, the opening and sentences that stand alone', () => {
  const d = draft('Paint dries in two hours. It needs a day before a second coat.', [
    { id: 'a', text: 'Paint dries in 2 hours.', samples: 5 },
    { id: 'b', text: 'Wait a day before a second coat.', samples: 3 },
    { id: 'c', text: 'Open a window.', samples: 1 },
  ])
  const ticks: Ticks = { a: { label: 'covered', at: [0] }, b: { label: 'covered', at: [1] }, c: { label: 'contradicted', at: [0] } }
  const s = score(d, ticks)
  assert.deepEqual(s.counts, { covered: 2, facts: 3, upFront: 2, top: 3, quotable: 1 })
  assert.equal(s.total, Math.round((70 * 2) / 3 + (15 * 2) / 3 + 15 / 2))
})

test('a draft with nothing ticked scores 0', () => {
  assert.equal(score(draft('Nothing here.', [{ id: 'a', text: 'Paint dries in 2 hours.' }]), {}).total, 0)
})

test('the mark fails when too many contradicted facts are ticked', () => {
  const c = (truth: 'covered' | 'contradicted', got: 'covered' | 'missing', i: number) => ({
    draft: 'd', set: 'real' as const, keyword: 'k', kind: 'page' as const, half: 'check' as const, fact: `f${i}`, truth, at: [], got,
  })
  const good = Array.from({ length: 18 }, (_, i) => c('covered', 'covered', i))
  assert.equal(summary([...good, c('contradicted', 'missing', 90)]).passes, true)
  assert.equal(summary([...good, c('contradicted', 'covered', 90)]).passes, false)
})
