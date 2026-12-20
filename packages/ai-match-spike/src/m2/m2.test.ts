import assert from 'node:assert/strict'
import test from 'node:test'
import { halfOf, metrics, passes, type Case } from './cases.ts'
import { judge, LEXICAL, prepare } from './lexical.ts'
import { decide, NO_FLAGS, type RuleOptions } from './rules.ts'
import { agrees, contentStems, oppositeIn, allStems, quantities, spelling } from './text.ts'

test('amounts: words, ranges and units become one range in a base unit', () => {
  assert.deepEqual(quantities('Touch dry: 1–2 hours.'), [{ lo: 60, hi: 120, dim: 'time' }])
  assert.deepEqual(quantities('let it sit for 30 minutes to an hour'), [{ lo: 30, hi: 60, dim: 'time' }])
  assert.deepEqual(quantities('seven to nine hours'), [{ lo: 420, hi: 540, dim: 'time' }])
  assert.deepEqual(quantities('Heat to 165°F'), [{ lo: 74, hi: 74, dim: 'temp' }])
  assert.deepEqual(quantities('A score of 661-734'), [{ lo: 661, hi: 734, dim: 'count' }])
})

test('amounts: spaced dashes, compound durations and words that are not units', () => {
  assert.deepEqual(quantities('2 - 4 hours'), [{ lo: 120, hi: 240, dim: 'time' }])
  assert.deepEqual(quantities('1 hour and 30 minutes'), [{ lo: 90, hi: 90, dim: 'time' }])
  assert.deepEqual(quantities('1 hour 20 minutes at 180°C'), [{ lo: 80, hi: 80, dim: 'time' }, { lo: 180, hi: 180, dim: 'temp' }])
  assert.deepEqual(quantities('3 to 4 in a row'), [{ lo: 3, hi: 4, dim: 'count' }])
  assert.deepEqual(quantities('2 per day and 5 per cent'), [{ lo: 2, hi: 2, dim: 'count' }, { lo: 5, hi: 5, dim: 'percent' }])
  assert.deepEqual(quantities('ages 18 and 64'), [{ lo: 18, hi: 18, dim: 'count' }, { lo: 64, hi: 64, dim: 'count' }])
  assert.deepEqual(quantities('between 18 and 64'), [{ lo: 18, hi: 64, dim: 'count' }])
  assert.deepEqual(quantities('store at −5 °C'), [{ lo: -5, hi: -5, dim: 'temp' }])
  assert.deepEqual(quantities('1 hour to 1 day'), [{ lo: 60, hi: 1440, dim: 'time' }])
  assert.deepEqual(quantities('1 hour–1 day'), [{ lo: 60, hi: 1440, dim: 'time' }])
  assert.ok(!agrees(quantities('5 °C')[0], quantities('-5 °C')[0]))
  assert.ok(!agrees({ lo: 661, hi: 661, dim: 'count' }, { lo: 664, hi: 664, dim: 'count' }))
  assert.ok(!agrees({ lo: 661, hi: 734, dim: 'count' }, { lo: 735, hi: 735, dim: 'count' }))
})

test('"7 hours a night" is a rate, not a second amount', () => {
  assert.deepEqual(quantities('7 hours a night'), [{ lo: 420, hi: 420, dim: 'time' }])
})

test('amounts agree when a value sits in the range or ranges overlap, not at an end point', () => {
  const r = (lo: number, hi: number) => ({ lo, hi, dim: 'time' as const })
  assert.ok(agrees(r(30, 60), r(30, 30)))
  assert.ok(agrees(r(420, 540), r(420, 480)))
  assert.ok(!agrees(r(360, 480), r(240, 360)))
  assert.ok(!agrees(r(60, 60), r(30, 30)))
  assert.ok(!agrees(r(60, 60), { lo: 60, hi: 60, dim: 'temp' }))
  const c = { lo: 99, hi: 100, dim: 'temp' as const }
  assert.ok(agrees(c, c))
})

test('Australian and US spellings fold to one form', () => {
  assert.equal(spelling('mould'), spelling('mold'))
  assert.equal(spelling('colour'), spelling('color'))
  assert.equal(spelling('organise'), spelling('organize'))
  assert.equal(spelling('hour'), 'hour')
  assert.deepEqual(contentStems('Remove the mould from tyres'), contentStems('remove the mold from tires'))
})

test('opposites: the passage has the opposite word and not the word', () => {
  assert.equal(oppositeIn(allStems('Oil paints dry more slowly'), allStems('Oil paints dry faster')), null)
  assert.ok(oppositeIn(allStems('Warm weather speeds drying'), allStems('Cold weather slows drying')))
  assert.equal(oppositeIn(allStems('dry slowly'), allStems('dry slowly, not fast')), null)
})

test('words matcher: covers a paraphrase, not a different amount', () => {
  const p = prepare('Latex paint is touch dry in 1 to 2 hours. Oil paint takes much longer.')
  const o = { ...LEXICAL, numbers: 'units' as const }
  assert.equal(judge(p, { id: 'a', text: 'Touch Dry: 1–2 hours.' }, o).label, 'covered')
  assert.equal(judge(p, { id: 'b', text: 'Touch Dry: 6–8 hours.' }, o).label, 'missing')
})

test('the same text always gives the same labels', () => {
  const text = 'Water most houseplants every 1-2 weeks. Check the soil first. Terracotta dries faster.'
  const facts = ['Water every 1 to 2 weeks.', 'Check the soil.', 'Plastic pots dry faster.'].map((t, i) => ({ id: `f${i}`, text: t }))
  const run = () => facts.map((f) => judge(prepare(text), f, LEXICAL))
  assert.deepEqual(run(), run())
})

test('rules: entailment covers, a contradicting passage cannot cover by words', () => {
  const o: RuleOptions = { entail: 0.9, cover: 0.35, coverWithNumbers: 0.25, veto: 0.5, numbers: true, opposites: true, ...NO_FLAGS }
  const c = { at: [0], share: 0.8, sim: 0.8, numbersOk: true, opposite: false, entailment: 0.1, contradiction: 0.1 }
  assert.equal(decide([c], o, false).label, 'covered')
  assert.equal(decide([{ ...c, contradiction: 0.9 }], o, false).label, 'missing')
  assert.equal(decide([{ ...c, share: 0, entailment: 0.95 }], o, false).label, 'covered')
  assert.equal(decide([{ ...c, share: 0, entailment: 0.95, numbersOk: false }], o, true).label, 'missing')
})

test('the halves alternate and the bar needs precision, recall and right flags', () => {
  assert.deepEqual([0, 1, 2, 3].map(halfOf), ['tune', 'check', 'tune', 'check'])
  const c = (truth: Case['truth'], got: Case['got']): Case => ({ draft: 'd', set: 'real', keyword: 'k', kind: 'page', half: 'tune', fact: 'f', truth, at: [], got })
  const good = [...Array(9)].map(() => c('covered', 'covered')).concat([c('missing', 'covered'), c('covered', 'missing')])
  assert.ok(passes(metrics(good)))
  assert.ok(!passes(metrics([...good, c('missing', 'contradicted')])))
  assert.ok(!passes(metrics([...good, c('missing', 'covered')])))
})
