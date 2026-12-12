import { describe, expect, it } from 'vitest'
import { BREAK, blocksFromDoc, compile, countTokens, credit, score, status, stem, tokenize, type Block } from '../src/index.ts'
import { brief } from './fixture.ts'

const p = (text: string): Block => ({ type: 'p', text })

describe('tokenize', () => {
  it('lower-cases, strips accents and apostrophes, folds plurals', () => {
    expect(tokenize("Crème brûlée isn't Bubbles")).toEqual(['creme', 'brulee', 'isnt', 'bubble'])
  })
  it('splits hyphens without breaking the phrase', () => {
    expect(tokenize('all-purpose flour')).toEqual(['all', 'purpose', 'flour'])
  })
  it('breaks phrases at sentence punctuation', () => {
    expect(tokenize('flour, water. Done')).toEqual(['flour', BREAK, 'water', BREAK, 'done'])
  })
  it('stems plurals only', () => {
    expect(['starters', 'berries', 'glass', 'bus', 'feeding', 'boxes'].map(stem)).toEqual(['starter', 'berry', 'glass', 'bus', 'feeding', 'boxe'])
  })
})

describe('counting', () => {
  const m = compile([{ variants: ['sourdough starter'] }, { variants: ['starter'] }, { variants: ['whole wheat', 'whole wheat flour'] }])
  const count = (s: string) => countTokens(m, tokenize(s))
  it('lets different terms overlap', () => {
    expect(count('A sourdough starter. Your starter.')).toEqual([1, 2, 0])
  })
  it('never counts two variants of one term for the same words', () => {
    expect(count('whole wheat flour and whole wheat')).toEqual([0, 0, 2])
  })
  it('does not match across punctuation', () => {
    expect(count('sourdough, starter')).toEqual([0, 1, 0])
  })
})

describe('credit and status', () => {
  it('is zero when missing and full at the bottom of the range', () => {
    expect(credit(0, 5)).toBe(0)
    expect(credit(5, 5)).toBe(1)
    expect(credit(50, 5)).toBe(1)
  })
  it('rewards the first uses most', () => {
    const steps = [1, 2, 3, 4, 5].map((n) => credit(n, 5) - credit(n - 1, 5))
    for (let i = 1; i < steps.length; i++) expect(steps[i]!).toBeLessThan(steps[i - 1]!)
  })
  it('gives full credit for one use when the range starts at one', () => {
    expect(credit(1, 1)).toBe(1)
  })
  it('names the four states', () => {
    expect([0, 1, 3, 9].map((n) => status(n, 2, 5))).toEqual(['missing', 'low', 'ok', 'over'])
  })
})

describe('score', () => {
  it('is 0 for an empty draft and 100 for one that meets everything', () => {
    expect(score(brief, []).score).toBe(0)
    const full: Block[] = [
      { type: 'h1', text: 'How to make a sourdough starter' },
      p('A sourdough starter needs flour. Feed the sourdough starter.'),
      { type: 'h2', text: 'Feeding with flour' },
      p('Your sourdough starter is fed.'),
      { type: 'h2', text: 'Next' },
    ]
    const r = score(brief, full)
    expect(r.terms.map((t) => t.status)).toEqual(['ok', 'ok', 'ok'])
    expect(r.checks.every((c) => c.pass)).toBe(true)
    expect(r.score).toBe(100)
    expect(r.actions).toEqual([])
  })

  it('adds up exactly as documented', () => {
    const r = score(brief, [{ type: 'h1', text: 'Sourdough starter' }, p('Flour flour flour flour flour flour. Feed.')])
    // sourdough starter: missing in body? No: the title counts as text too.
    const [ss, feed, flour] = r.terms
    expect(ss).toMatchObject({ count: 1, status: 'low', inRange: 0.5 })
    expect(feed).toMatchObject({ count: 1, status: 'low' })
    expect(flour).toMatchObject({ count: 6, status: 'over', credit: 1, inRange: 0.5 })
    const cov = (3 * credit(1, 3) + 2 * credit(1, 2) + 1) / 6
    const use = (3 * 0.5 + 2 * 0.5 + 0.5) / 6
    expect(r.coverage).toBe(cov)
    expect(r.usage).toBe(use)
    expect(r.structure).toBe(0.25)
    expect(r.score).toBe(Math.round(100 * (0.7 * cov + 0.2 * use + 0.1 * 0.25)))
  })

  it('counts a weighted check for its share of the structure part', () => {
    const weighted = structuredClone(brief)
    weighted.checks[0]!.weight = 3
    const titled = score(weighted, [{ type: 'h1', text: 'Sourdough starter' }])
    expect(titled.checks.map((c) => c.pass)).toEqual([true, false, false, false])
    expect(titled.structure).toBe(3 / 6)
    const untitled = score(weighted, [p('flour')])
    expect(untitled.checks.find((c) => c.id === 'title')!.gain).toBe((100 * 0.1 * 3) / 6)
    const open = untitled.actions.reduce((s, x) => s + x.gain, 0)
    expect(open + 100 * (0.7 * untitled.coverage + 0.2 * untitled.usage + 0.1 * untitled.structure)).toBeCloseTo(100, 9)
  })

  it('scores a brief without check weights as before', () => {
    expect(score(brief, [{ type: 'h1', text: 'Sourdough starter' }]).structure).toBe(0.25)
  })

  it('gain for every open action sums to the points missing', () => {
    const r = score(brief, [p('flour')])
    const open = r.actions.reduce((s, a) => s + a.gain, 0)
    const exact = 100 * (0.7 * r.coverage + 0.2 * r.usage + 0.1 * r.structure)
    expect(open + exact).toBeCloseTo(100, 9)
  })

  it('is deterministic and orders actions stably', () => {
    const blocks = [p('feed flour'), { type: 'h2', text: 'x' } as Block]
    expect(JSON.stringify(score(brief, blocks))).toBe(JSON.stringify(score(structuredClone(brief), structuredClone(blocks))))
  })

  it('does not pass keyword checks on a partial keyword', () => {
    const r = score(brief, [{ type: 'h1', text: 'Sourdough bread' }, p('starter')])
    expect(r.checks.find((c) => c.id === 'title')!.pass).toBe(false)
    expect(r.checks.find((c) => c.id === 'intro')!.pass).toBe(false)
  })
})

describe('blocksFromDoc', () => {
  it('flattens a Tiptap document', () => {
    const doc = {
      type: 'doc',
      content: [
        { type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'Title' }] },
        { type: 'paragraph', content: [{ type: 'text', text: 'One ' }, { type: 'text', text: 'two' }] },
        { type: 'bulletList', content: [{ type: 'listItem', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'item' }] }] }] },
        { type: 'heading', attrs: { level: 4 }, content: [{ type: 'text', text: 'Deep' }] },
        { type: 'paragraph' },
      ],
    }
    expect(blocksFromDoc(doc)).toEqual([
      { type: 'h1', text: 'Title' },
      { type: 'p', text: 'One two' },
      { type: 'li', text: 'item' },
      { type: 'h3', text: 'Deep' },
    ])
  })
})
