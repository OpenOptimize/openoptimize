import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openingByRule, parts } from './cite.ts'
import { asks, points, type Listed } from './facts.ts'
import { opening, readOpening } from './opening.ts'
import { pasted, score, shown, states, type Tick } from './score.ts'
import { tips } from './tips.ts'

const facts = (...t: [string, number][]): Listed[] => t.map(([text, n], i) => ({ id: `f${i}`, text, samples: Array.from({ length: n }, (_, k) => `s${k}`) }))
const egg = facts(['Transfer the eggs to ice water to stop cooking.', 6], ['Soft-boiled eggs: 4 to 6 minutes.', 3], ['An ice water bath stops the cooking process.', 3], ['Soft-boiled, with a runny yolk: 5 minutes.', 2], ['Hard-boiled eggs: 10 to 12 minutes.', 2])
const pts = points('how long to boil eggs', egg, 12)
const tick = (label: Tick['label'], ...at: number[]): Tick => ({ label, at })
const none = { answer: null, specific: null, start: null }

test('repeats become one point, and a time answers "how long"', () => {
  assert.deepEqual(pts.map((p) => [p.facts.map((f) => f.id), p.weight]), [[['f0', 'f2'], 1], [['f1', 'f3'], 3], [['f4'], 3]])
})

test('amounts for different things stay apart, and rival amounts for one thing are one point', () => {
  const p = points('how much water should you drink a day', facts(['Men: about 2.6 litres (10 cups) per day.', 2], ['Women: about 2.1 litres (8 cups) per day.', 2], ['Men: about 3.7 litres per day.', 2]), 12)
  assert.deepEqual(p.map((x) => x.facts.map((f) => f.id)), [['f0', 'f2'], ['f1']])
})

test('what a question asks for', () => {
  assert.deepEqual(['how long to roast lamb', 'how often should you mow', 'when to plant tomatoes', 'how much does a will cost', 'how much sleep does a toddler need', 'what temperature should a fridge be', 'how to sharpen a knife'].map(asks), ['time', 'often', 'when', 'money', 'amount', 'amount', 'other'])
})

test('covering any fact of a point covers it, and a contradiction earns nothing', () => {
  const s = states('x', pts, { f2: tick('covered', 0), f1: tick('contradicted', 0) })
  assert.deepEqual(s, ['covered', 'contradicted', 'missing'])
  assert.equal(score(pts, s, none).total, Math.round((80 * 1) / 7))
})

test('three pasted facts do not count, two do', () => {
  const all = { f0: tick('covered', 0), f1: tick('covered', 1), f4: tick('covered', 2) }
  const three = [egg[0].text, egg[1].text, egg[4].text].join('\n')
  assert.deepEqual(states(three, pts, all), ['copied', 'copied', 'copied'])
  assert.deepEqual(states(three, pts, all, false), ['covered', 'covered', 'covered'])
  assert.equal(pasted([egg[0].text, egg[1].text].join('\n'), pts).size, 0)
})

test('the opening leaves headings out, and a yes needs a line that is there', () => {
  assert.deepEqual(opening([{ type: 'h1', text: 'Eggs' }, { type: 'p', text: 'Ten minutes. Then cool.' }]), ['Ten minutes.', 'Then cool.'])
  assert.deepEqual(readOpening('A Y 2\nB Y 9\nC N', 2), { answer: 1, specific: null, start: null })
  assert.equal(readOpening('', 2), null)
})

test('tips lead with the opening, then checks, then what is missing', () => {
  const t = { f1: tick('contradicted', 0) }
  const got = tips('Soft eggs take an hour.', pts, states('x', pts, t), t, { answer: 0, specific: 0, start: null })
  assert.match(got[0], /^Cut the introduction/)
  assert.match(got[1], /^Check this\. Your draft says: "Soft eggs take an hour\."/)
  assert.match(got[2], /it answers the question.*Hard-boiled/)
  assert.equal(shown(pts), false)
})

test('citability and structure come from the text alone', () => {
  const p = parts('how long to boil eggs', [
    { type: 'h1', text: 'Eggs' }, { type: 'p', text: 'Boil eggs for ten minutes. It is easy to do well.' },
    { type: 'h2', text: 'How long to boil eggs' }, { type: 'li', text: 'According to the council, eggs keep for 7 days.' },
    { type: 'h2', text: 'Storage' }, { type: 'p', text: 'Is that all there is?' },
  ])
  assert.deepEqual([p.standsAlone, p.amounts, p.sources, p.subject, p.matching, p.questions, p.short], [2 / 4, 2 / 4, 1 / 4, 2 / 4, 1 / 2, 1 / 2, 1])
})

test('the opening by rule: an amount of the right kind, or an instruction', () => {
  const at = (k: string, text: string) => openingByRule(k, [{ type: 'p', text }])
  assert.deepEqual(at('how long to boil eggs', 'Boil eggs for 10 minutes. Then cool them.'), { answer: 0, specific: 0, start: 0 })
  assert.deepEqual(at('how long to boil eggs', 'Eggs are a popular breakfast. They cost $6. Boil them for 10 minutes.'), { answer: 2, specific: 1, start: null })
  assert.deepEqual(at('how to clean gutters', 'Have you looked up lately? Gutters matter.'), { answer: null, specific: null, start: null })
  assert.equal(at('how to clean gutters', 'Scoop first. To clean gutters, remove the leaves by hand.').answer, 1)
})
