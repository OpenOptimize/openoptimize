import { describe, expect, it } from 'vitest'
import { BREAK, blocksFromDoc, compile, countTokens, findUses, locate, tokenizeBlocks, tokenizeSpans, credit, score, shape, status, stem, tokenize, type Block, type Brief, type PMNode } from '../src/index.ts'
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
  it('never normalises a long run of accents at once, and reads it the same', () => {
    // Normalising takes time that grows with the square of a run of accents. The runs it is given are measured, not timed.
    const real = String.prototype.normalize
    let longest = 0
    String.prototype.normalize = function (this: string, form?: string) {
      for (const run of this.match(/(?:(?!\u034F)[\p{M}\uFF9E\uFF9F])+/gu) ?? []) longest = Math.max(longest, run.length)
      return real.call(this, form)
    }
    try {
      const accents = '\u0301\u0316'.repeat(50_000)
      expect(tokenize(`cre${accents}me brule${'\u0301'.repeat(31)}e`)).toEqual(['creme', 'brulee'])
      expect(tokenizeSpans(`a${accents} b`).tokens).toEqual(['a', 'b'])
      tokenize('\uFF9E\u0316'.repeat(50_000))
    } finally {
      String.prototype.normalize = real
    }
    expect(longest).toBe(30)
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

  it('reads numbered lists and linked or formatted text like any other text, and skips a dividing line', () => {
    const marked = (text: string, type: string, attrs?: object) => ({ type: 'text', text, marks: [{ type, attrs }] })
    const doc = {
      type: 'doc',
      content: [
        { type: 'paragraph', content: [{ type: 'text', text: 'Read ' }, marked('the guide', 'link', { href: 'https://example.com' }), { type: 'text', text: ' ' }, marked('first', 'strike'), marked(' now', 'code')] },
        { type: 'horizontalRule' },
        { type: 'orderedList', attrs: { start: 1 }, content: [
          { type: 'listItem', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Mix' }] }] },
          { type: 'listItem', content: [{ type: 'paragraph', content: [marked('Wait', 'underline')] }] },
        ] },
      ],
    }
    expect(blocksFromDoc(doc)).toEqual([
      { type: 'p', text: 'Read the guide first now' },
      { type: 'li', text: 'Mix' },
      { type: 'li', text: 'Wait' },
    ])
  })
})

describe('deep headings', () => {
  it('reads headings below the third level as subheadings, as the brief builder does on ranking pages', () => {
    const h = (level: number, text: string) => ({ type: 'heading', attrs: { level }, content: [{ type: 'text', text }] })
    const blocks = blocksFromDoc({ type: 'doc', content: [h(1, 'Title'), h(2, 'Two'), h(4, 'Four'), h(6, 'Six')] })
    expect(blocks.map((b) => b.type)).toEqual(['h1', 'h2', 'h3', 'h3'])
    expect(shape(blocks).subheadings).toBe(3)
  })
})

describe('tables', () => {
  const p = (text: string) => ({ type: 'paragraph', content: [{ type: 'text', text }] })
  const cell = (type: string, ...content: object[]) => ({ type, content })
  const doc = {
    type: 'doc',
    content: [
      p('Before'),
      { type: 'table', content: [
        { type: 'tableRow', content: [cell('tableHeader', p('Job')), cell('tableHeader', p('Typical cost'))] },
        { type: 'tableRow', content: [cell('tableCell', p('Gutter clean'), p('single storey')), cell('tableCell', { type: 'paragraph' })] },
      ] },
    ],
  }

  it('reads each cell as one block that is not a paragraph, and skips empty cells', () => {
    expect(blocksFromDoc(doc)).toEqual([
      { type: 'p', text: 'Before' },
      { type: 'other', text: 'Job' },
      { type: 'other', text: 'Typical cost' },
      { type: 'other', text: 'Gutter clean single storey' },
    ])
  })

  it('counts terms and words in cells but not the cells as paragraphs', () => {
    const blocks = blocksFromDoc(doc)
    expect(shape(blocks).paragraphs).toBe(1)
    // A phrase does not run from one cell into the next.
    const m = compile([{ variants: ['typical cost'] }, { variants: ['job typical'] }])
    expect(countTokens(m, tokenizeBlocks(blocks))).toEqual([1, 0])
  })
})

describe('range checks', () => {
  const h2 = (text: string): Block => ({ type: 'h2', text })
  const image: Block = { type: 'image', text: '' }
  const ranged: Brief = {
    ...brief,
    checks: [
      { id: 'title', kind: 'keyword_in_title', weight: 5 },
      { id: 'intro', kind: 'keyword_in_intro' },
      { id: 'subheadings', kind: 'subheading_range', min: 2, max: 4 },
      { id: 'heading-terms', kind: 'terms_in_subheadings', min: 1 },
      { id: 'paragraphs', kind: 'paragraph_range', min: 3, max: 3 },
      { id: 'images', kind: 'image_range', min: 0, max: 2 },
    ],
  }
  const check = (blocks: Block[], id: string) => score(ranged, blocks).checks.find((c) => c.id === id)!

  it('counts subheadings, paragraphs and images, and nothing else', () => {
    const blocks: Block[] = [{ type: 'h1', text: 'T' }, h2('a'), { type: 'h3', text: 'b' }, p('x'), { type: 'li', text: 'y' }, { type: 'quote', text: 'z' }, image]
    expect(shape(blocks)).toEqual({ subheadings: 2, paragraphs: 1, images: 1 })
    const r = score(ranged, blocks)
    expect([r.subheadings, r.paragraphs, r.images]).toEqual([2, 1, 1])
  })

  it('passes inside the range and fails on either side', () => {
    expect(check([h2('a')], 'subheadings').pass).toBe(false)
    expect(check([h2('a'), h2('b')], 'subheadings').pass).toBe(true)
    expect(check([h2('a'), h2('b'), h2('c'), h2('d')], 'subheadings').pass).toBe(true)
    expect(check([h2('a'), h2('b'), h2('c'), h2('d'), h2('e')], 'subheadings').pass).toBe(false)
  })

  it('says the target, where the draft stands and what to change', () => {
    expect(check([h2('a')], 'subheadings')).toMatchObject({ label: 'Subheadings: 2 to 4 (this draft has 1)', fix: 'Add 1 more subheading' })
    expect(check([p('a'), p('b'), p('c'), p('d'), p('e')], 'paragraphs')).toMatchObject({ label: 'Paragraphs: 3 (this draft has 5)', fix: 'Merge or cut 2 paragraphs' })
    expect(check([image, image, image], 'images')).toMatchObject({ label: 'Images: up to 2 (this draft has 3)', fix: 'Remove 1 image', pass: false })
    expect(check([], 'images').pass).toBe(true)
  })

  it('shares the structure part by weight, the title taking half', () => {
    const r = score(ranged, [])
    expect(r.checks.map((c) => c.gain)).toEqual([5, 1, 1, 1, 1, 0])
    expect(r.structure).toBeCloseTo(0.1, 12)
  })

  it('scores a brief without the new checks as it always did', () => {
    const blocks = [{ type: 'h1', text: 'Sourdough starter' } as Block, h2('Feed'), h2('Flour'), p('sourdough starter flour')]
    const before = score(brief, blocks)
    const after = score(brief, [...blocks, image, image, image])
    expect(after.score).toBe(before.score)
    expect(after.checks).toEqual(before.checks)
    expect(before.checks.map((c) => c.label)).toEqual(['Keyword in the title', 'Keyword in the first 100 words', 'At least 2 subheadings', 'Brief terms in subheadings (1 or more)'])
    expect(before.structure).toBe(1)
  })

  it('reads images from an editor document, with or without alt text', () => {
    const doc = {
      type: 'doc',
      content: [
        { type: 'image', attrs: { src: 'https://a.example/a.png', alt: 'sourdough starter' } },
        { type: 'paragraph', content: [{ type: 'text', text: 'Words' }, { type: 'image', attrs: { src: 'https://a.example/b.png' } }] },
      ],
    }
    expect(blocksFromDoc(doc)).toEqual([image, p('Words'), image])
    expect(score(brief, blocksFromDoc(doc)).terms[0]!.count).toBe(0)
  })
})

describe('where a term is used', () => {
  const samples = [
    'Feed your sourdough starter. Starters need flour, water; and time!',
    "Crème brûlée isn't Bubbles’ all-purpose flour",
    'ＦＵＬＬ width ﬁne ½ cup İstanbul ΟΔΟΣ straße 東京 naïve — dash/slash (brackets)',
    '  ', '', "''", 'a', 'End with apostrophe\'',
  ]
  it('finds the same tokens as counting does, and where each one sits', () => {
    for (const text of samples) {
      const spans = tokenizeSpans(text)
      expect(spans.tokens).toEqual(tokenize(text))
      expect(spans.at).not.toBeNull()
      spans.tokens.forEach((t, k) => {
        const written = text.slice(spans.at![2 * k]!, spans.at![2 * k + 1]!)
        if (t === BREAK) expect(written).toBe('')
        else expect(tokenize(written)).toEqual([t])
      })
    }
  })
  it('covers the words as written: plural, accent and inner apostrophe included', () => {
    const text = "Bubbles’ crème isn't here"
    const { at } = tokenizeSpans(text)
    const words = [0, 1, 2, 3].map((k) => text.slice(at![2 * k]!, at![2 * k + 1]!))
    expect(words).toEqual(['Bubbles', 'crème', "isn't", 'here'])
  })
  it('finds every use it counts, in the right block', () => {
    const m = compile([{ variants: ['sourdough starter'] }, { variants: ['starter'] }, { variants: ['whole wheat', 'whole wheat flour'] }])
    const blocks: Block[] = [p('A sourdough starter. Starter, whole-wheat flour'), { type: 'image', text: '' }, p('sourdough'), p('starters')]
    const uses = findUses(m, blocks)
    expect(uses.map((u) => [u.term, u.block, blocks[u.block]!.text.slice(u.from, u.to)])).toEqual([
      [0, 0, 'sourdough starter'], [1, 0, 'starter'], [1, 0, 'Starter'], [2, 0, 'whole-wheat flour'], [1, 3, 'starters'],
    ])
    const counted = countTokens(m, tokenizeBlocks(blocks))
    expect(counted.map((_, term) => uses.filter((u) => u.term === term).length)).toEqual(counted)
  })

  const t = (text: string, ...marks: string[]): PMNode => ({ type: 'text', text, ...(marks.length ? { marks: marks.map((type) => ({ type })) } : {}) })
  const para = (...content: PMNode[]): PMNode => ({ type: 'paragraph', content })
  const cell = (...content: PMNode[]): PMNode => ({ type: 'tableCell', content })
  const doc: PMNode = {
    type: 'doc',
    content: [
      { type: 'heading', attrs: { level: 1 }, content: [t('How to make a sourdough starter')] },
      para(t('Your '), t('sourdough ', 'bold'), t('starter', 'bold', 'italic'), t(' needs feeding. Flour'), { type: 'hardBreak' }, t('and water.')),
      { type: 'bulletList', content: [{ type: 'listItem', content: [para(t('Fed twice a day')), para(t('with flour'))] }] },
      { type: 'image', attrs: { src: 'https://example.com/a.png' } },
      para(),
      { type: 'table', content: [{ type: 'tableRow', content: [cell(para(t('Sourdough')), para(), para(t('starter flours'))), cell(para(t('feed')))] }] },
    ],
  }
  const at = (root: PMNode, path: number[]): PMNode => path.reduce((n, i) => n.content![i]!, root)

  it('places each use in the document, split where formatting or a paragraph divides it', () => {
    const uses = locate(brief, doc)
    const written = uses.map((u) => [brief.terms[u.term]!.id, ...u.pieces.map((piece) => at(doc, piece.path).text!.slice(piece.from, piece.to))])
    expect(written).toEqual([
      ['sourdough-starter', 'sourdough starter'],
      ['sourdough-starter', 'sourdough ', 'starter'],
      ['feed', 'feeding'],
      ['flour', 'Flour'],
      ['feed', 'Fed'],
      ['flour', 'flour'],
      ['sourdough-starter', 'Sourdough', 'starter'],
      ['flour', 'flours'],
      ['feed', 'feed'],
    ])
    for (const u of uses) for (const piece of u.pieces) expect(at(doc, piece.path).type).toBe('text')
  })
  it('finds exactly as many uses of each term as the score counts', () => {
    const counts = score(brief, blocksFromDoc(doc)).terms.map((r) => r.count)
    const found = brief.terms.map((_, term) => locate(brief, doc).filter((u) => u.term === term).length)
    expect(found).toEqual(counts)
    expect(counts).toEqual([3, 3, 3])
  })
  it('reads a line break as the end of a word and of a phrase', () => {
    const broken: PMNode = { type: 'doc', content: [para(t('Feed the sourdough'), { type: 'hardBreak' }, t('starter with flour'), { type: 'hardBreak' }, { type: 'hardBreak' }, t('and water'))] }
    const [block] = blocksFromDoc(broken)
    expect(block!.text).toBe('Feed the sourdough\nstarter with flour\n\nand water')
    expect(tokenize(block!.text)).toEqual(['feed', 'the', 'sourdough', BREAK, 'starter', 'with', 'flour', BREAK, 'and', 'water'])
    const result = score(brief, [block!])
    expect(result.words).toBe(8)
    // "sourdough starter" is split by the break, so only the single words count.
    expect(brief.terms.map((term, i) => [term.id, result.terms[i]!.count])).toEqual([['sourdough-starter', 0], ['feed', 1], ['flour', 1]])
    expect(locate(brief, broken).map((u) => u.pieces.map((piece) => at(broken, piece.path).text!.slice(piece.from, piece.to)))).toEqual([['Feed'], ['flour']])
  })
  it('reads a document into the same blocks with or without their sources', () => {
    expect(blocksFromDoc(doc).map((b) => b.text)).toEqual(['How to make a sourdough starter', 'Your sourdough starter needs feeding. Flour\nand water.', 'Fed twice a day', 'with flour', '', 'Sourdough starter flours', 'feed'])
  })
})
