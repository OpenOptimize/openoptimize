import { getSchema } from '@tiptap/core'
import { describe, expect, it } from 'vitest'
import { changesOf, summaryOf, textRuns, type Change } from '../src/lib/changes'
import { draftExtensions } from '../src/lib/draft-schema'

const schema = getSchema(draftExtensions())
const p = (...content: unknown[]) => ({ type: 'paragraph', content: content.map((c) => (typeof c === 'string' ? { type: 'text', text: c } : c)) })
const h = (text: string, level = 2) => ({ type: 'heading', attrs: { level }, content: [{ type: 'text', text }] })
const image = (src: string, alt = '') => ({ type: 'image', attrs: { src, alt } })
const list = (...items: string[]) => ({ type: 'bulletList', content: items.map((t) => ({ type: 'listItem', content: [p(t)] })) })
const doc = (...content: unknown[]) => { const node = schema.nodeFromJSON({ type: 'doc', content }); node.check(); return node }

/** Each change as plain text, to read. */
function said(before: ReturnType<typeof doc>, after: ReturnType<typeof doc>): string[] {
  return changesOf(before, after).map((c: Change) => {
    if (c.kind === 'removed') return `-${c.text}`
    if (c.kind === 'removed-block') return `--${c.what === 'text' ? '' : `${c.what} `}${c.text}`
    const text = after.textBetween(c.from, c.to)
    return `${c.kind === 'added' ? '+' : c.kind === 'added-block' ? '++' : '~'}${text}`
  })
}

describe('text', () => {
  it('goes word by word, and reads a rewritten phrase as one change', () => {
    expect(textRuns('Choose a small pot.', 'Choose a much larger pot.')).toEqual([
      { kind: 'same', text: 'Choose a ' }, { kind: 'removed', text: 'small' }, { kind: 'added', text: 'much larger' }, { kind: 'same', text: ' pot.' },
    ])
    expect(textRuns('one two three', 'four five three').map((r) => r.text)).toEqual(['one two', 'four five', ' three'])
    expect(textRuns('', 'new')).toEqual([{ kind: 'added', text: 'new' }])
    expect(textRuns('same', 'same')).toEqual([{ kind: 'same', text: 'same' }])
  })
})

describe('drafts', () => {
  it('finds nothing in the same draft', () => {
    expect(said(doc(h('A'), p('Some words here.')), doc(h('A'), p('Some words here.')))).toEqual([])
  })

  it('marks words in an edited block, and whole blocks put in or taken out', () => {
    expect(said(
      doc(h('Title'), p('Water the plant the day before.'), p('A paragraph that goes.')),
      doc(h('Title'), p('Water the plant two days before.'), p('Something else altogether new.')),
    )).toEqual(['-the day', '+two days', '++Something else altogether new.', '--A paragraph that goes.'])
  })

  it('shows a moved paragraph as taken out and put in', () => {
    const [a, b, c] = ['First words here', 'Second text there', 'Third thing now'].map((t) => p(t))
    expect(said(doc(a, b, c), doc(b, c, a)).sort()).toEqual(['++First words here', '--First words here'])
  })

  it('goes into lists and tables', () => {
    expect(said(doc(list('one apple', 'two pears')), doc(list('one apple', 'two ripe pears', 'three figs')))).toEqual(['+ripe ', '++three figs'])
    const cell = (text: string) => ({ type: 'tableCell', content: [p(text)] })
    const table = (...cells: string[]) => ({ type: 'table', content: [{ type: 'tableRow', content: cells.map(cell) }] })
    expect(said(doc(table('Pot size', '10 cm')), doc(table('Pot size', '12 cm')))).toEqual(['-10', '+12'])
  })

  it('covers images, links and formatting', () => {
    expect(said(doc(p('Text'), image('/a.png', 'A pot')), doc(p('Text'), image('/b.png')))).toEqual(['++', '--image A pot'])
    expect(said(doc(image('/a.png', 'A')), doc(image('/a.png', 'B')))).toEqual(['~'])
    const linked = (href: string) => ({ type: 'text', text: 'here', marks: [{ type: 'link', attrs: { href } }] })
    expect(said(doc(p('Read ', linked('https://a.example'))), doc(p('Read ', linked('https://b.example'))))).toEqual(['~Read here'])
    expect(said(doc(h('Same', 2)), doc(h('Same', 3)))).toEqual(['~Same'])
  })

  it('shows a new link, look or heading beside a changed word', () => {
    const linked = (href: string) => ({ type: 'text', text: 'the full guide', marks: [{ type: 'link', attrs: { href } }] })
    expect(said(doc(p('Read ', linked('https://a.example'), ' today.')), doc(p('Read ', linked('https://b.example'), ' tomorrow.')))).toEqual(['~Read the full guide tomorrow.', '-today', '+tomorrow'])
    expect(said(doc(p('One two three four')), doc(h('One two three five')))).toEqual(['~One two three five', '-four', '+five'])
    expect(said(doc(p('One ', { type: 'text', text: 'two', marks: [{ type: 'bold' }] }, ' three four')), doc(p('One ', { type: 'text', text: 'two', marks: [{ type: 'bold' }] }, ' three five')))).toEqual(['-four', '+five'])
  })

  it('shows lines, and a list made another way', () => {
    const line = { type: 'horizontalRule' }
    const item = (...content: unknown[]) => ({ type: 'listItem', content })
    const of = (type: string, ...content: unknown[]) => ({ type, content })
    expect(said(doc(p('A'), p('B')), doc(p('A'), line, p('B')))).toEqual(['++'])
    expect(said(doc(p('A'), line, p('B')), doc(p('A'), p('B')))).toEqual(['--line '])
    expect(said(doc(list('one', 'two')), doc(of('orderedList', item(p('one')), item(p('two')))))).toEqual(['~one', '~two'])
    expect(said(doc(list('one', 'two')), doc(of('bulletList', item(p('one'), of('bulletList', item(p('two')))))))).toEqual(['~two'])
    expect(said(doc(list('one', 'two')), doc(of('bulletList', item(p('one'), p('two')))))).toEqual(['~two'])
  })

  it('goes a character at a time in writing without spaces', () => {
    const [before, after] = [doc(p('每年清洁排水沟两次就足够了')), doc(p('每年清洁排水沟三次就足够了'))]
    expect(said(before, after)).toEqual(['-两', '+三'])
  })

  it('copes with one enormous block', () => {
    const many = (letter: string) => doc(p(Array.from({ length: 70_000 }, (_, i) => `${letter}${i}`).join(' ')))
    expect(changesOf(many('a'), many('b')).length).toBeGreaterThan(0)
    expect(textRuns(Array(70_000).fill('a').join(' '), Array(70_000).fill('b').join(' '))).toHaveLength(2)
  })

  it('places changes after a line break where they are', () => {
    const br = { type: 'hardBreak' }
    expect(said(doc(p('One line', br, 'and two')), doc(p('One line', br, 'and three')))).toEqual(['-two', '+three'])
  })

  it('compares two long drafts quickly', () => {
    const long = (seed: number) => doc(...Array.from({ length: 200 }, (_, i) => p(Array.from({ length: 50 }, (_, w) => `w${(i * 50 + w * (w % 9 === seed ? seed : 1)) % 997}`).join(' '))))
    const started = performance.now()
    expect(changesOf(long(2), long(3)).length).toBeGreaterThan(100)
    expect(performance.now() - started).toBeLessThan(2000)
  })
})

describe('the summary', () => {
  const summary = (before: ReturnType<typeof doc>, after: ReturnType<typeof doc>) => summaryOf(changesOf(before, after), after)
  it('counts words, and other changes on their own', () => {
    expect(summary(doc(p('Same.')), doc(p('Same.')))).toBe('The draft text is the same.')
    expect(summary(doc(p('One two three four.')), doc(p('One two three five.')))).toBe('1 word added, 1 word removed.')
    expect(summary(doc(h('Heading', 2), image('/a.png', 'Four words of alt')), doc(h('Heading', 3)))).toBe('2 other changes.')
  })
})
