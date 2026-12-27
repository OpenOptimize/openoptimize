import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { LONG_PARAGRAPH, SCORER_VERSION, blocksFromDoc, isQuestion, listsInDoc, readiness, readinessFromDoc, score, tablesInDoc, type Block, type Brief, type PageMeta, type PMNode, type ReadinessCheckId } from '../src/index.ts'
import { brief } from './fixture.ts'

const h = (level: 1 | 2 | 3, text: string): Block => ({ type: level === 1 ? 'h1' : level === 2 ? 'h2' : 'h3', text })
const p = (text: string): Block => ({ type: 'p', text })
const li = (text: string): Block => ({ type: 'li', text })
const words = (n: number) => Array.from({ length: n }, (_, i) => `word${i}`).join(' ')

const answer = 'A sourdough starter is flour and water left to ferment until wild yeast makes it bubble and rise.' // 18 words
const good: PageMeta = {
  title: 'How to make a sourdough starter in a week', // 41 characters
  description: 'Make a sourdough starter from flour and water in about a week. What to feed it, how often, and how to tell when it is ready to bake with.', // 137
}
const ready: Block[] = [
  h(1, 'How to make a sourdough starter'),
  p(answer),
  h(2, 'What do you need?'),
  li('Flour'),
  li('Water'),
  h(2, 'Feeding the starter'),
  p('Feed it every day.'),
]

const check = (id: ReadinessCheckId, blocks: Block[], meta: PageMeta = good, tables = 0, b: Brief = brief) => readiness(b, blocks, meta, tables).checks.find((c) => c.id === id)!

describe('AI search tips', () => {
  it('passes every check for a ready draft', () => {
    const r = readiness(brief, ready, good)
    expect(r.checks.filter((c) => !c.pass)).toEqual([])
    expect(r.scorer).toBe(SCORER_VERSION)
  })
  it('gives no number: only the checks, each pass or fail', () => {
    const r = readiness(brief, ready, { title: '', description: '' })
    expect(Object.keys(r).sort()).toEqual(['checks', 'scorer'])
    expect(r.checks.map((c) => [c.id, c.pass])).toEqual([
      ['lists_or_tables', true],
      ['long_paragraphs', true],
      ['vague_claims', true],
      ['question_headings', true],
      ['heading_order', true],
      ['title_and_description', false],
    ])
    for (const c of r.checks) expect(Object.keys(c).sort()).toEqual(['about', 'fix', 'found', 'id', 'name', 'pass'])
  })
  it('explains every check, and gives a fix only when it fails', () => {
    const poor = [h(3, 'Rye'), p(`Cutting-edge ${words(LONG_PARAGRAPH)}`)]
    for (const c of readiness(brief, poor).checks) {
      expect(c.name && c.about && c.found && c.fix).toBeTruthy()
      expect(c.pass).toBe(false)
    }
    for (const c of readiness(brief, ready, good).checks) expect(c.fix).toBe('')
  })
})

describe('short paragraphs', () => {
  it('asks for the first long one to be split, and reads only paragraphs', () => {
    expect(check('long_paragraphs', [p(words(LONG_PARAGRAPH))]).pass).toBe(true)
    expect(check('long_paragraphs', [li(words(LONG_PARAGRAPH + 1))]).pass).toBe(true)
    expect(check('long_paragraphs', [p('Short.'), p(words(LONG_PARAGRAPH + 1)), p(words(200))])).toMatchObject({ pass: false, found: '2 paragraphs are over 120 words; the longest has 200.' })
    expect(check('long_paragraphs', [p(words(LONG_PARAGRAPH + 1))]).fix).toMatch(/^Split the paragraph that starts "word0 word1 /)
  })
})

describe('headings in order', () => {
  it('wants one title, first, and an H2 before any H3', () => {
    expect(check('heading_order', [h(1, 'Starter'), h(2, 'Feeding'), h(3, 'Rye'), h(2, 'Storing')]).pass).toBe(true)
    expect(check('heading_order', [h(2, 'Feeding'), h(3, 'Rye')])).toMatchObject({ pass: false, found: 'The draft has no title (H1).' })
    expect(check('heading_order', [h(1, 'Starter'), h(1, 'Feeding')]).fix).toBe('Make "Feeding" an H2')
    expect(check('heading_order', [h(2, 'Feeding'), h(1, 'Starter')]).fix).toBe('Move the title to the top')
    expect(check('heading_order', [h(1, 'Starter'), h(3, 'Rye'), h(2, 'Feeding')]).fix).toBe('Make it an H2')
  })
})

describe('vague claims', () => {
  it('names the first and counts the rest', () => {
    expect(check('vague_claims', [p('Our cutting-edge jar works. Studies show it, and experts agree.')])).toMatchObject({ pass: false, found: 'The draft says "cutting-edge" and 2 more like it.' })
    expect(check('vague_claims', [p('A 2024 study by CSIRO found it doubled in six hours.')]).pass).toBe(true)
  })
  it('is left out where the draft is not in English', () => {
    expect(check('vague_claims', ready, good, 0, { ...brief, locale: { ...brief.locale, language: 'fr' } })).toBeUndefined()
  })
})

describe('question headings', () => {
  it('count a question mark inside ornament quotes', () => {
    expect(['❝どうする？❞', '❛どうする？❜', '❮How?❯'].map((t) => isQuestion(t, false))).toEqual([true, true, true])
  })
  it('reads a question mark in any language and a question word in English', () => {
    expect(['What do you need?', 'How to feed a starter', 'Is rye better', 'Faut-il du seigle ?', '¿Qué harina usar'].map((t) => isQuestion(t))).toEqual([true, true, true, true, true])
    expect(['Feeding the starter', 'Whatever works', 'Howling yeast'].map((t) => isQuestion(t))).toEqual([false, false, false])
    expect(isQuestion('Comment nourrir le levain', false)).toBe(false)
  })
  it('reads the Arabic question mark, and a question mark inside closing quotes', () => {
    expect(isQuestion('كيف أبدأ؟', false)).toBe(true)
    expect(isQuestion('Is it “ready?”', false)).toBe(true)
    const arabic: Brief = { ...brief, locale: { ...brief.locale, language: 'ar' } }
    expect(check('question_headings', [h(2, 'كيف أبدأ؟')], good, 0, arabic).pass).toBe(true)
  })
  it('reads a question mark before closing quotes in other conventions, spaced or not', () => {
    expect(['„Ist das fertig?“', '« Comment faire ? »', '«Comment faire?»', '「どうする？」', 'Is it ready? ', '‹ Prêt ? ›', '＂どうする？＂', '＇どうする？＇'].map((t) => isQuestion(t, false))).toEqual([true, true, true, true, true, true, true, true])
    const japanese: Brief = { ...brief, locale: { ...brief.locale, language: 'ja' } }
    expect(check('question_headings', [h(2, '＂どうする？＂')], good, 0, japanese).pass).toBe(true)
    expect(isQuestion('„Das ist fertig.“', false)).toBe(false)
    const german: Brief = { ...brief, locale: { ...brief.locale, language: 'de' } }
    const french: Brief = { ...brief, locale: { ...brief.locale, language: 'fr' } }
    expect(check('question_headings', [h(2, '„Ist das fertig?“')], good, 0, german).pass).toBe(true)
    expect(check('question_headings', [h(2, '« Comment faire ? »')], good, 0, french).pass).toBe(true)
  })
  it('reads past opening punctuation to the question word', () => {
    expect(['“How do you feed it”', '(Why rye)'].map((t) => isQuestion(t))).toEqual([true, true])
  })
  it('counts every subheading level: the editor reads H4 to H6 as H3', () => {
    const doc = { type: 'doc', content: [{ type: 'heading', attrs: { level: 4 }, content: [{ type: 'text', text: 'What now?' }] }] }
    expect(blocksFromDoc(doc)).toEqual([{ type: 'h3', text: 'What now?' }])
    expect(check('question_headings', blocksFromDoc(doc))).toMatchObject({ pass: true, found: '1 of 1 subheading is a question (aim for 1).' })
  })
  it('wants a quarter of the subheadings, and at least one', () => {
    const subs = (asked: number, of: number) => Array.from({ length: of }, (_, i) => h(i % 2 ? 3 : 2, i < asked ? `Why step ${i}` : `Step ${i}`))
    expect(check('question_headings', subs(1, 4))).toMatchObject({ pass: true, found: '1 of 4 subheadings is a question (aim for 1).' })
    expect(check('question_headings', subs(1, 5))).toMatchObject({ pass: false, found: '1 of 5 subheadings is a question (aim for 2).', fix: 'Phrase 1 more subheading as a question' })
    expect(check('question_headings', subs(0, 8)).fix).toBe('Phrase 2 more subheadings as questions')
  })
  it('fails a draft with no subheadings', () => {
    expect(check('question_headings', [p(answer)])).toMatchObject({ pass: false, found: 'The draft has no subheadings yet.', fix: 'Add a subheading phrased as a question' })
  })
})

describe('lists or tables', () => {
  it('passes a list', () => {
    expect(check('lists_or_tables', ready)).toMatchObject({ pass: true, found: 'The draft has a list.' })
  })
  it('finds a list whose only text is in a quote, which the blocks read as a quote', () => {
    const para = (text: string) => ({ type: 'paragraph', content: text ? [{ type: 'text', text }] : [] })
    const doc = { type: 'doc', content: [{ type: 'bulletList', content: [{ type: 'listItem', content: [para(''), { type: 'blockquote', content: [para('Mix flour and water.')] }] }] }] }
    expect(blocksFromDoc(doc)).toEqual([{ type: 'quote', text: 'Mix flour and water.' }])
    expect(listsInDoc(doc)).toBe(1)
    expect(readiness(brief, blocksFromDoc(doc), undefined, tablesInDoc(doc), listsInDoc(doc)).checks.find((c) => c.id === 'lists_or_tables')).toMatchObject({ pass: true, found: 'The draft has a list.' })
    // An empty list item is no list.
    expect(listsInDoc({ type: 'doc', content: [{ type: 'bulletList', content: [{ type: 'listItem', content: [para(' ')] }] }] })).toBe(0)
  })
  it('says a list is there without counting paragraphs as items', () => {
    const para = (text: string) => ({ type: 'paragraph', content: [{ type: 'text', text }] })
    const doc = { type: 'doc', content: [{ type: 'bulletList', content: [{ type: 'listItem', content: [para('Flour'), para('Water')] }] }] }
    expect(check('lists_or_tables', blocksFromDoc(doc), good, tablesInDoc(doc))).toMatchObject({ pass: true, found: 'The draft has a list.' })
    expect(check('lists_or_tables', [li('Flour')], good, 2).found).toBe('The draft has a list and 2 tables.')
  })
  it('passes a table', () => {
    expect(check('lists_or_tables', [p(answer)], good, 1)).toMatchObject({ pass: true, found: 'The draft has 1 table.' })
  })
  it('fails with neither', () => {
    expect(check('lists_or_tables', [p(answer), { type: 'quote', text: 'A quote' }])).toMatchObject({ pass: false, fix: 'Turn steps, options or a comparison into a list or table' })
  })
  it('counts tables in a document, nested or not', () => {
    const table = { type: 'table', content: [{ type: 'tableRow', content: [{ type: 'tableCell', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Rye' }] }] }] }] }
    expect(tablesInDoc({ type: 'doc', content: [table, { type: 'blockquote', content: [table] }] })).toBe(2)
    expect(tablesInDoc({ type: 'doc', content: [] })).toBe(0)
  })
})

describe('title and description', () => {
  it('passes when both are in the general guides for a brief without its own', () => {
    expect(check('title_and_description', ready)).toMatchObject({ pass: true, found: 'The SEO title has 41 characters and the meta description 137.' })
  })
  it('uses the brief\'s own lengths when it checks them', () => {
    const own: Brief = { ...brief, checks: [...brief.checks, { id: 't', kind: 'seo_title_length', min: 45, max: 60 }] }
    expect(check('title_and_description', ready, good, 0, own)).toMatchObject({ pass: false, fix: 'Lengthen the SEO title by 4 characters' })
  })
  it('says what to do with each field that is off', () => {
    expect(check('title_and_description', ready, { title: '', description: '' }).fix).toBe('Write an SEO title of 30 to 60 characters and write a meta description of 120 to 160 characters')
    expect(check('title_and_description', ready, { title: 'x'.repeat(65), description: good.description }).fix).toBe('Shorten the SEO title by 5 characters')
  })
})

describe('the content score', () => {
  it('is the same whatever the readiness checks find', () => {
    // Readiness is worked out apart from score(): changing what only readiness reads leaves the content score as it was.
    const withList = score(brief, [...ready])
    const withoutList = score(brief, ready.map((b) => (b.type === 'li' ? p(b.text) : b)))
    expect(withList.score).toBe(withoutList.score)
    expect(score(brief, ready, good)).toEqual(score(brief, ready, { title: '', description: '' }))
    expect(Object.keys(score(brief, ready))).not.toContain('readiness')
  })
})

describe('browser and server', () => {
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url))
  const run = (request: object) => {
    const done = spawnSync(process.execPath, [cli], { input: JSON.stringify(request), encoding: 'utf8' })
    expect(done.status, done.stderr).toBe(0)
    return JSON.parse(done.stdout) as unknown
  }
  const para = (text: string) => ({ type: 'paragraph', content: [{ type: 'text', text }] })
  const heading = (level: number, text: string) => ({ type: 'heading', attrs: { level }, content: [{ type: 'text', text }] })
  const doc: PMNode = {
    type: 'doc',
    content: [
      heading(1, 'How to make a sourdough starter'),
      para(answer),
      heading(2, 'What do you need?'),
      { type: 'table', content: [{ type: 'tableRow', content: [{ type: 'tableCell', content: [para('Rye')] }] }] },
      heading(2, 'Feeding'),
      para('Feed it every day.'),
    ],
  }

  it('give the same readiness for a document, with or without fields', () => {
    for (const meta of [good, { title: 'Starter', description: '' }, undefined]) {
      const m = meta ?? { title: '', description: '' }
      expect(run({ op: 'readiness', brief, doc, meta })).toEqual(readiness(brief, blocksFromDoc(doc), m, tablesInDoc(doc), listsInDoc(doc)))
    }
    expect((run({ op: 'readiness', brief, doc, meta: good }) as { checks: { pass: boolean }[] }).checks.every((c) => c.pass)).toBe(true)
    // A list whose only text is a quote is found on both sides.
    const quoted: PMNode = { type: 'doc', content: [{ type: 'bulletList', content: [{ type: 'listItem', content: [{ type: 'blockquote', content: [para('Mix flour and water.')] }] }] }] }
    expect(run({ op: 'readiness', brief, doc: quoted })).toEqual(readiness(brief, blocksFromDoc(quoted), undefined, 0, 1))
  })

  it('give the same readiness for blocks, with tables passed in', () => {
    expect(run({ op: 'readiness', brief, blocks: ready, meta: good })).toEqual(readiness(brief, ready, good))
    expect(run({ op: 'readiness', brief, blocks: [p(answer)], tables: 1 })).toEqual(readiness(brief, [p(answer)], undefined, 1))
    expect(run({ op: 'readiness', brief, blocks: [p(answer)], lists: 1 })).toEqual(readiness(brief, [p(answer)], undefined, 0, 1))
  })

  it('read a document the same way wherever it is shown', () => {
    // A list whose only text is a quote: the Scoring screen once read it with no list count and disagreed with the editor.
    const quoted: PMNode = { type: 'doc', content: [para(answer), { type: 'bulletList', content: [{ type: 'listItem', content: [para(''), { type: 'blockquote', content: [para('Mix flour and water.')] }] }] }] }
    const advice = readinessFromDoc(brief, quoted)
    expect(advice).toEqual(readiness(brief, blocksFromDoc(quoted), undefined, tablesInDoc(quoted), listsInDoc(quoted)))
    expect(advice.checks.find((c) => c.id === 'lists_or_tables')!.pass).toBe(true)
    expect(run({ op: 'readiness', brief, doc: quoted })).toEqual(advice)
  })

  it('leave the score op as it was', () => {
    expect(run({ op: 'score', brief, doc, meta: good })).toEqual(score(brief, blocksFromDoc(doc), good))
  })
})
