import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { aiAverage, aiScore, pointsOf, readReply, requestsFor, score, type AiFact, type AiInput, type AiTick, type Block } from '../src/index.ts'
import { asks, holds } from '../src/ai/points.ts'
import { openingOf, readForm, readOpening } from '../src/ai/form.ts'
import { stemmer } from '../src/ai/stemmer.ts'
import { quantities, splitSentences } from '../src/ai/words.ts'
import { brief } from './fixture.ts'

const facts = (...list: [string, number][]): AiFact[] => list.map(([text, n]) => ({ text, samples: Array.from({ length: n }, (_, k) => `s${k}`) }))
const tick = (label: AiTick['label'], ...quotes: string[]): AiTick => ({ label, quotes })
const p = (text: string): Block => ({ type: 'p', text })
const h2 = (text: string): Block => ({ type: 'h2', text })

const EGGS = facts(
  ['Transfer the eggs to ice water to stop cooking.', 6],
  ['Soft-boiled eggs: 4 to 6 minutes.', 3],
  ['An ice water bath stops the cooking process.', 3],
  ['Soft-boiled, with a runny yolk: 5 minutes.', 2],
  ['Hard-boiled eggs: 10 to 12 minutes.', 2],
)

/** Eight points for a "how to" keyword, three of them given by a third of the answers. */
const GUTTERS = facts(
  ['Scoop leaves out with a small trowel.', 8],
  ['Flush the downpipes with a garden hose.', 7],
  ['Set the ladder on firm level ground.', 6],
  ['Wear thick gloves against sharp metal edges.', 2],
  ['Book a professional for double storey houses.', 2],
  ['Fit mesh guards to keep debris away.', 2],
  ['Autumn storms bring the heaviest blockages.', 2],
  ['Check brackets for rust and loose screws.', 2],
)
const input = (over: Partial<AiInput> = {}): AiInput => ({ keyword: 'how to clean gutters', facts: GUTTERS, answers: 12, ticks: {}, ...over })
const SCOOP = 'Remove the leaves by hand or scoop them with a trowel.'
const LADDER = 'Lean your ladder on soft garden soil.'
const draft: Block[] = [{ type: 'h1', text: 'Gutters' }, p(`${SCOOP} ${LADDER}`)]

describe('points', () => {
  it('puts facts that say the same thing together, and a time answers "how long"', () => {
    expect(pointsOf('how long to boil eggs', EGGS, 12).map((x) => [x.facts.map((f) => EGGS.findIndex((e) => e.text === f)), x.weight])).toEqual([[[0, 2], 1], [[1, 3], 3], [[4], 3]])
  })
  it('keeps amounts for different things apart', () => {
    const water = facts(['Men: about 2.6 litres (10 cups) per day.', 2], ['Women: about 2.1 litres (8 cups) per day.', 2], ['Men: about 3.7 litres per day.', 2])
    expect(pointsOf('how much water should you drink a day', water, 12).map((x) => x.facts.length)).toEqual([2, 1])
  })
  it('joins remarks on one product only, whatever the names share', () => {
    const on = (about: string, said: string): AiFact => ({ text: `${about}: ${said}`, about, samples: ['a', 'b'] })
    const groups = (...list: AiFact[]) => pointsOf('best garden camera', list, 12).map((x) => x.facts.length)
    const [one, two] = ['Acme Link Cam A1 Kit', 'Acme Link Cam B2 Kit']
    expect(groups(on(one, '360° pan and tilt.'), on(two, '4G SIM connectivity.'), on(two, '360° pan and tilt.'))).toEqual([1, 1, 1])
    expect(groups(on(one, 'local card storage.'), on(one, 'local card recording, no subscription.'), on(one, 'runs on batteries.'))).toEqual([2, 1])
    // A shorter form of the name is the same product; another number is not.
    expect(groups(on('Acme A1', '4K resolution.'), on('Acme Link A1', 'resolution: 2K.'), on('Acme A2', '4K resolution.'))).toEqual([2, 1])
    // A line about no product is not a remark on one.
    expect(groups(on(one, 'local card storage.'), { text: 'Acme cameras have local card storage.', samples: ['a', 'b'] })).toEqual([1, 1])
  })
  it('reads one product under its different spellings, and never two under a name they share', () => {
    const on = (about: string, said = 'local card storage.'): AiFact => ({ text: `${about}: ${said}`, about, samples: ['a', 'b'] })
    const groups = (keyword: string, ...list: AiFact[]) => pointsOf(keyword, list, 12).map((x) => x.facts.length)
    const best = 'best garden camera'
    for (const [a, b] of [['Oil-Based Paints', 'Oil-based / alkyd paint'], ['The Acme A1', 'Acme Link A1'], ["De'Longhi", 'DeLonghi'], ['Black & Decker', 'Black and Decker']] as const)
      expect(groups(best, on(a), on(b)), a).toEqual([2])
    for (const [a, b] of [['Acme One', 'Acme Five'], ['Model S', 'Model Y'], ['A Series', 'S Series'], ['Acme 3', 'Acme 4']] as const) expect(groups(best, on(a), on(b)), a).toEqual([1, 1])
    // "Acme" could be either, so it joins the first and never brings the two together.
    expect(groups(best, on('Acme'), on('Acme A1'), on('Acme B2'))).toEqual([2, 1])
    expect(groups(best, on('Acme A1'), on('Acme'), on('Acme B2'))).toEqual([2, 1])
    // A name and an amount leave no word to share.
    const dry = 'how long does paint take to dry'
    expect(groups(dry, on('Oil-based paint', '6 to 8 hours.'), on('Oil-based paints', '6 to 24 hours.'), on('Water-based paint', '1 to 2 hours.'))).toEqual([2, 1])
    const cured: AiFact = { text: 'Oil-based paint, full cure: 7 to 30 days.', about: 'Oil-based paint, Full cure', samples: ['a', 'b'] }
    expect(groups(dry, on('Oil-based paint', '6 to 8 hours.'), cured)).toEqual([1, 1])
  })
  it('needs one point that many answers give, or two that give the amount asked for', () => {
    const listed = GUTTERS.map((f, i) => ({ ...f, samples: f.samples.slice(0, i ? 2 : 8) }))
    expect(aiScore(input({ facts: listed }), draft).why).toBeNull()
    expect(aiScore(input({ facts: listed.map((f) => ({ ...f, samples: ['a', 'b'] })) }), draft).why).toBe('few_facts')
    const times = listed.map((f, i) => (i ? f : { ...f, text: 'It takes 2 to 3 hours.' }))
    expect(aiScore(input({ keyword: 'how long does it take to clean gutters', facts: times }), draft).why).toBe('few_facts')
  })
  it('knows what a keyword asks for', () => {
    expect(['how long to roast lamb', 'how often should you mow', 'when to plant tomatoes', 'how much does a will cost', 'how much sleep does a toddler need', 'what temperature should a fridge be', 'how to sharpen a knife'].map(asks)).toEqual(['time', 'often', 'when', 'money', 'amount', 'amount', 'other'])
  })
  it('tells how long from how often, and a unit from a place in a row', () => {
    const time = (line: string) => holds('time', line)
    expect(['Boil eggs for ten minutes.', 'Boil eggs for 2 hrs.', 'Allow 2 to 3 business days.', 'Wait half an hour.', 'It takes 6-8 weeks.', 'Allow 2  h to rise.'].map(time)).toEqual([true, true, true, true, true, true])
    expect(['There are 3 pans in the second drawer.', 'Water it twice a day.', 'Use 2 cups. Days go by.', 'It is sold in three countries this year.', 'Sketch it with a 2H pencil.'].map(time)).toEqual([false, false, false, false, false])
  })
  it('reads a very long keyword at once', () => {
    const started = performance.now()
    asks('how much is x '.repeat(20_000))
    expect(performance.now() - started).toBeLessThan(500)
  })
})

describe('Coverage', () => {
  it('is the weight covered over all the weight, from the saved labels', () => {
    const r = aiScore(input({ ticks: { [GUTTERS[0]!.text]: tick('covered', SCOOP) } }), draft)
    expect(r.points.map((x) => x.weight)).toEqual([3, 3, 3, 1, 1, 1, 1, 1])
    expect(r.coverage).toBeCloseTo(3 / 14, 12)
    expect(r.points[0]).toMatchObject({ state: 'covered', by: 'model', quotes: [SCOOP], gain: 0 })
    expect(r.points[1]!.gain).toBeCloseTo((70 * 3) / 14, 12)
  })
  it('gives nothing for a contradiction and warns with the sentence', () => {
    const r = aiScore(input({ ticks: { [GUTTERS[2]!.text]: tick('contradicted', LADDER) } }), draft)
    expect(r.coverage).toBe(0)
    expect(r.warnings).toEqual([{ fact: GUTTERS[2]!.text, quote: LADDER }])
  })
  it('gives no warning when it points at no sentence, or at one no longer there', () => {
    for (const quotes of [[], ['The ladder went.']]) {
      const r = aiScore(input({ ticks: { [GUTTERS[2]!.text]: tick('contradicted', ...quotes) } }), draft)
      expect(r.warnings).toEqual([])
      expect(r.points[2]!.state).toBe('missing')
    }
  })
  it("puts the writer's word first, both ways", () => {
    const ticks = { [GUTTERS[0]!.text]: tick('covered', SCOOP), [GUTTERS[2]!.text]: tick('contradicted', LADDER) }
    const r = aiScore(input({ ticks, choices: { [GUTTERS[0]!.text]: 'missing', [GUTTERS[2]!.text]: 'covered' } }), draft)
    expect(r.points.slice(0, 3).map((x) => [x.state, x.by])).toEqual([['missing', 'writer'], ['missing', null], ['covered', 'writer']])
    expect(r.warnings).toEqual([])
  })
  it('lets a choice speak only for its own fact', () => {
    const twin = { text: 'Scoop out leaves using a trowel or scoop.', samples: GUTTERS[0]!.samples }
    const r = aiScore(input({ facts: [...GUTTERS, twin], ticks: { [GUTTERS[0]!.text]: tick('covered', SCOOP) }, choices: { [twin.text]: 'missing' } }), draft)
    expect(r.points[0]).toMatchObject({ state: 'covered', by: 'model' })
  })
  it('is not fooled by a fact named like a built-in property', () => {
    const odd = facts(['constructor', 2], ['toString', 2])
    expect(aiScore(input({ facts: odd }), draft).points.map((x) => x.state)).toEqual(['missing', 'missing'])
  })
})

describe('a pasted list', () => {
  const paste = (n: number) => [...draft, ...GUTTERS.slice(0, n).map((f): Block => ({ type: 'li', text: f.text }))]
  const ticks = Object.fromEntries(GUTTERS.map((f) => [f.text, tick('covered', f.text)]))
  it('counts for nothing from three facts on', () => {
    const three = aiScore(input({ ticks: Object.fromEntries(Object.entries(ticks).slice(0, 3)) }), paste(3))
    expect([three.pasted, three.coverage, three.points[0]!.state]).toEqual([true, 0, 'copied'])
    const two = aiScore(input({ ticks: Object.fromEntries(Object.entries(ticks).slice(0, 2)) }), paste(2))
    expect([two.pasted, two.points[0]!.state]).toEqual([false, 'covered'])
  })
  it('does not earn a point through a similar fact that was not pasted', () => {
    const twin = { text: 'Scoop out leaves using a trowel or scoop.', samples: GUTTERS[0]!.samples }
    const list = [...GUTTERS, twin]
    const r = aiScore(input({ facts: list, ticks: { [twin.text]: tick('covered', GUTTERS[0]!.text) } }), paste(3))
    expect(r.points[0]!.facts).toContain(twin.text)
    expect(r.points[0]!.state).toBe('copied')
  })
  it("cannot be talked round by the writer's own mark", () => {
    const r = aiScore(input({ choices: { [GUTTERS[0]!.text]: 'covered' } }), paste(3))
    expect(r.points[0]).toMatchObject({ state: 'copied', by: 'writer' })
  })
  it('leaves alone a point the draft makes in its own words', () => {
    const mine = 'Metal edges cut, so protect your hands.'
    const r = aiScore(input({ ticks: { [GUTTERS[3]!.text]: tick('covered', mine) } }), [...paste(3), p(mine)])
    expect(r.points[3]!.state).toBe('covered')
  })
  const TWIN = { text: 'Scoop out leaves using a trowel or scoop.', samples: GUTTERS[0]!.samples }
  const twinOf = (blocks: Block[], ...quotes: string[]) => aiScore(input({ facts: [...GUTTERS, TWIN], ticks: { [TWIN.text]: tick('covered', ...quotes) } }), blocks).points[0]!.state
  it('is still found with a mark on a line of its own in it', () => {
    const broken = [...draft, p('Scoop leaves out\n•\nwith a small trowel.'), ...paste(3).slice(-2)]
    expect(aiScore(input(), broken).pasted).toBe(true)
  })
  it('is still found when a pasted fact is spread over two sentences', () => {
    const spread = ['Yesterday, scoop leaves out.', 'With a small trowel, obviously.']
    expect(twinOf([...draft, p(spread.join(' ')), ...paste(4).slice(-3)], ...spread)).toBe('copied')
  })
  it('needs a sentence that is still there and about the fact', () => {
    const weather = 'The weather is pleasant today.'
    expect(twinOf(paste(3), GUTTERS[0]!.text, 'Use a trowel on the leaves.')).toBe('copied')
    expect(twinOf([...paste(3), p(weather)], GUTTERS[0]!.text, weather)).toBe('copied')
    expect(twinOf(paste(3), GUTTERS[0]!.text, SCOOP)).toBe('covered')
  })
  it.each(['Wear thick gloves.', '4) Wear thick gloves.', '(b) Wear thick gloves.'])('counts a short listed fact as a line of the list: %s', (line) => {
    const short = { text: 'Wear thick gloves.', samples: ['s0', 's1'] }
    const r = aiScore(input({ facts: [...GUTTERS, short], ticks: { [short.text]: tick('covered', line) } }), [...paste(3), p(line)])
    expect(r.points.find((x) => x.facts.includes(short.text))!.state).toBe('copied')
  })
  it('is still found with a word broken over two lines', () => {
    const list = paste(3).map((b) => ({ ...b, text: b.text.replace('downpipes', 'down-\npipes') }))
    expect(aiScore(input(), list).pasted).toBe(true)
  })
  it('finds a short fact broken over two lines, and counts the parts of a hyphenated word', () => {
    const short = { text: 'Wear thick gloves.', samples: ['s0', 's1'] }
    const parts = ['Wear thick', 'gloves.']
    const r = aiScore(input({ facts: [...GUTTERS, short], ticks: { [short.text]: tick('covered', ...parts) } }), [...paste(3), p(parts.join('\n'))])
    expect(r.points.find((x) => x.facts.includes(short.text))!.state).toBe('copied')
    const brush = { text: 'Use a long-handled brush.', samples: ['s0', 's1'] }
    expect(aiScore(input({ facts: [...GUTTERS, brush] }), [...paste(2), p(brush.text)]).pasted).toBe(true)
  })
  it.each([['Use a 1.5 mm drill bit.', 'Use a 15 mm drill bit.'], ['Use a teaspoon of salt.', 'Use a teaspoon of saltwater.']])('does not take one thing for another: %s', (fact, mine) => {
    expect(aiScore(input({ facts: [...GUTTERS, { text: fact, samples: ['s0', 's1'] }] }), [...paste(2), p(mine)]).pasted).toBe(false)
  })
  it("keeps a point when another of the writer's own sentences is edited", () => {
    const [mine, was] = ['Heavy-duty hand protection prevents cuts.', 'Choose a pair with reinforced palms.']
    const r = aiScore(input({ ticks: { [GUTTERS[3]!.text]: tick('covered', mine, was) } }), [...paste(3), p(`${mine} Look for reinforced palms.`)])
    expect(r.points[3]!.state).toBe('covered')
  })
  it("cannot be talked round by the writer's mark on a short pasted fact either", () => {
    const short = { text: 'Wear thick gloves.', samples: ['s0', 's1'] }
    const r = aiScore(input({ facts: [...GUTTERS, short], choices: { [short.text]: 'covered' } }), [...paste(3), p('4) Wear thick gloves.')])
    expect(r.points.find((x) => x.facts.includes(short.text))!.state).toBe('copied')
  })
  it('is still found with a soft hyphen from a PDF in it', () => {
    const list = paste(3).map((b) => ({ ...b, text: b.text.replace('small trowel', 'small tro\u00ADwel') }))
    expect(aiScore(input(), list).pasted).toBe(true)
  })
  it("takes a sentence of the writer's own in quite other words, or with the same amount", () => {
    const tank = { text: 'The tank holds 2 litres.', samples: ['s0', 's1'] }
    const mine = 'Maximum capacity is 2,000 mL.'
    const state = (...quotes: string[]) => aiScore(input({ facts: [...GUTTERS, tank], ticks: { [tank.text]: tick('covered', ...quotes) } }), [...paste(3), p(mine)]).points.find((x) => x.lead === tank.text)!.state
    expect([state(mine), state(mine, GUTTERS[0]!.text)]).toEqual(['covered', 'covered'])
  })
})

describe('Answer up front', () => {
  const at = (keyword: string, text: string) => readOpening(keyword, [p(text)])
  it('wants an amount of the right kind, or an instruction', () => {
    const boil = 'Boil eggs for 10 minutes.'
    expect(at('how long to boil eggs', `${boil} Then cool them.`)).toEqual({ answer: boil, specific: boil, start: boil })
    expect(at('how long to boil eggs', 'Eggs are a popular breakfast. They cost $6. Boil them for 10 minutes.')).toEqual({ answer: 'Boil them for 10 minutes.', specific: 'They cost $6.', start: null })
    expect(at('how to clean gutters', 'Have you looked up lately? Gutters matter.')).toEqual({ answer: null, specific: null, start: null })
    expect(at('how to clean gutters', 'Scoop first. To clean gutters, remove the leaves by hand.').answer).toMatch(/^To clean/)
  })
  it('reads the first 100 words and no headings', () => {
    expect(openingOf([{ type: 'h1', text: 'Eggs' }, p('Ten minutes. Then cool.')])).toEqual(['Ten minutes.', 'Then cool.'])
    expect(openingOf([p(`${'word '.repeat(100)}end. Late.`)])).toHaveLength(1)
  })
})

describe('Clear and quotable', () => {
  it('counts headings on the topic, short sections and sentences that stand alone', () => {
    const f = readForm('how long to boil eggs', [
      { type: 'h1', text: 'Eggs' }, p('Boil eggs for ten minutes. It is easy to do well.'),
      h2('How long to boil eggs'), { type: 'li', text: 'According to the council, eggs keep for 7 days.' },
      h2('Storage'), p('Is that all there is?'),
    ])
    expect(f).toMatchObject({ subheadings: 2, matching: 1, sentences: 4, alone: 2, leaning: ['It is easy to do well.', 'Is that all there is?'] })
    expect(f.inShortSections / f.words).toBeCloseTo(14 / 25, 12)
  })
  it('gives no marks for sections with fewer than two subheadings, and names a long one', () => {
    expect(readForm('eggs', [h2('One'), p('Short text here now.')]).inShortSections).toBe(0)
    expect(readForm('eggs', [h2('One'), p('word '.repeat(301)), h2('Two'), p('Short.')]).long).toEqual(['One'])
  })
  it('says what to do for each check that is short of its marks', () => {
    const r = aiScore(input(), draft)
    for (const c of r.checks) expect([c.id, c.fix === '']).toEqual([c.id, c.gain === 0])
  })
})

describe('the score', () => {
  it('is out of 100 with the open points making up the rest', () => {
    const r = aiScore(input({ ticks: { [GUTTERS[0]!.text]: tick('covered', SCOOP) } }), draft)
    const open = [...r.points, ...r.checks].reduce((n, x) => n + x.gain, 0)
    expect(r.score! + open).toBeGreaterThan(99.4)
    expect(r.score! + open).toBeLessThan(100.6)
  })
  it('follows the workspace split', () => {
    const r = aiScore(input({ ticks: {}, weights: { coverage: 0, opening: 100, quotable: 0 } }), draft)
    expect(r.score).toBe(Math.round(100 * r.opening))
  })
  it('says why there is none', () => {
    const why = (over: Partial<AiInput>) => {
      const r = aiScore(input(over), draft)
      return [r.score, r.why]
    }
    expect(why({ ticks: null })).toEqual([null, 'unchecked'])
    expect(why({ facts: [] })).toEqual([null, 'no_facts'])
    expect(why({ facts: GUTTERS.slice(0, 7) })).toEqual([null, 'few_facts'])
    expect(why({ language: 'de' })).toEqual([null, 'language'])
    expect(why({ language: 'en-AU' })[1]).toBe(null)
  })
  it('follows the opening as the writer types, before any check', () => {
    const r = aiScore(input({ ticks: null }), draft)
    expect(r.coverage).toBe(null)
    expect(r.opening).toBeGreaterThan(0)
    expect(aiScore(input({ ticks: null }), []).opening).toBe(0)
  })
  it('never touches the content score', () => {
    const before = score(brief, draft)
    aiScore(input(), draft)
    expect(score({ ...brief, ai: { facts: GUTTERS } } as typeof brief, draft)).toEqual(before)
  })
  it('reads a very long run of anything in good time', () => {
    const start = Date.now()
    for (const run of ['?', ' ', '1', 'a', '1 ', 'a ', '-', '\u0301', "'"]) aiScore(input({ keyword: 'how long to clean gutters' }), [p(`x${run.repeat(100_000)}y`)])
    expect(Date.now() - start).toBeLessThan(5_000)
  })
})

describe('asking the model', () => {
  const text = [SCOOP, LADDER, 'Flush the pipes with a hose.'].join(' ')
  it('sends a few facts at a time with the closest sentences, in messages DataForSEO takes', () => {
    const got = requestsFor(GUTTERS.map((f) => f.text), text)
    expect(got.flatMap((r) => r.facts)).toEqual(GUTTERS.map((f) => f.text))
    for (const r of got) {
      expect(r.chain.length).toBeLessThanOrEqual(10)
      for (const m of [...r.chain, r.prompt]) expect(m.length).toBeLessThanOrEqual(499)
    }
    expect(got[0]!.shown).toContain(SCOOP)
  })
  it('asks about each fact by itself when told to, and cuts a long one between characters', () => {
    expect(requestsFor(GUTTERS.map((f) => f.text), text, true)).toHaveLength(8)
    const [r] = requestsFor(['🍞'.repeat(400)], text)
    for (const m of r!.chain) expect([m.length <= 499, /[\uD800-\uDBFF](?![\uDC00-\uDFFF])/.test(m)]).toEqual([true, false])
  })
  it('reads labels with their sentences, and notes a fact the model left out', () => {
    const request = { facts: ['a', 'b', 'c', 'd'], shown: ['one', 'two', 'three'] }
    expect(readReply('A C 1-2\nB: X 3, 9\nD M', request)).toEqual([tick('covered', 'one', 'two'), tick('contradicted', 'three'), null, tick('missing')])
    expect(readReply('', request)).toEqual([null, null, null, null])
    expect(readReply('A C 1-999999999999', { facts: ['a'], shown: ['one'] })).toEqual([tick('covered', 'one')])
  })
})

describe('words', () => {
  it('stems as Porter set out', () => {
    expect(['caresses', 'ponies', 'agreed', 'plastered', 'motoring', 'hopping', 'filing', 'happy', 'relational', 'adjustment', 'adoption', 'controlling', 'yes'].map(stemmer)).toEqual(['caress', 'poni', 'agre', 'plaster', 'motor', 'hop', 'file', 'happi', 'relat', 'adjust', 'adopt', 'control', 'ye'])
  })
  it('reads amounts as ranges', () => {
    expect(quantities('between 1 and 2 hours')).toEqual([{ lo: 60, hi: 120, dim: 'time' }])
    expect(quantities('1 hour 20 minutes')).toEqual([{ lo: 80, hi: 80, dim: 'time' }])
    expect(quantities('$300 to $900')[0]).toMatchObject({ lo: 300, dim: 'money' })
    expect(quantities('½ cup')).toEqual([{ lo: 125, hi: 125, dim: 'volume' }])
    for (const same of ['1½ cups', '1 1/2 cups', '1\u00A01/2 cups', '1-1/2 cups']) expect(quantities(same)).toEqual([{ lo: 375, hi: 375, dim: 'volume' }])
    expect(quantities('1/2 cup')).toEqual([{ lo: 125, hi: 125, dim: 'volume' }])
    expect(quantities('⅓ cup')).toEqual([{ lo: 83.25, hi: 83.25, dim: 'volume' }])
    expect(quantities('open 24/7').some((q) => q.lo < 1)).toBe(false)
  })
  it('ends a sentence after its closing quote', () => {
    expect(splitSentences('“Should I boil eggs for 10 minutes?” Discard the shells.')).toHaveLength(2)
  })
})

describe('on the server', () => {
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url))
  const run = (request: object) => {
    const done = spawnSync(process.execPath, [cli], { input: JSON.stringify(request), encoding: 'utf8' })
    expect(done.status, done.stderr).toBe(0)
    return JSON.parse(done.stdout) as unknown
  }
  it('gives the same as in the browser', () => {
    const ai = input({ ticks: { [GUTTERS[0]!.text]: tick('covered', SCOOP) } })
    expect(run({ op: 'ai_score', ai, blocks: draft })).toEqual(JSON.parse(JSON.stringify(aiScore(ai, draft))))
    const requests = run({ op: 'ai_requests', facts: GUTTERS.map((f) => f.text), blocks: draft }) as { facts: string[]; shown: string[] }[]
    expect(requests[0]!.shown).toContain(SCOOP)
    expect(run({ op: 'ai_read', replies: [{ reply: 'A C 1', request: requests[0] }] })).toEqual([readReply('A C 1', requests[0]!)])
  })
})

describe('the ranking pages\' average', () => {
  const page = (coverage: number, opening: number, quotable: number) => ({ coverage, opening, quotable })
  it('says nothing for fewer than three pages', () => {
    expect(aiAverage([page(1, 1, 1), page(1, 1, 1)])).toBeNull()
  })
  it('averages each part, then applies the split', () => {
    const pages = [page(1, 1, 0), page(0.5, 0, 0), page(0, 0.5, 1.5)]
    expect(aiAverage(pages)).toEqual({ coverage: 0.5, opening: 0.5, quotable: 0.5, score: 50, pages: 3 })
    expect(aiAverage([page(1, 0, 0), page(1, 0, 0), page(1, 0, 0)], { coverage: 60, opening: 20, quotable: 20 })!.score).toBe(60)
  })
})
