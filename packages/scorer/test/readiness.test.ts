import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { ANSWER_WORDS, SCORER_VERSION, blocksFromDoc, isQuestion, listsInDoc, readiness, readinessFromDoc, score, tablesInDoc, type Block, type Brief, type PageMeta, type PMNode, type ReadinessCheckId } from '../src/index.ts'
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

describe('AI search advice', () => {
  it('passes every check for a ready draft and none for an empty one', () => {
    const r = readiness(brief, ready, good)
    expect(r.checks.filter((c) => !c.pass)).toEqual([])
    expect(r.scorer).toBe(SCORER_VERSION)
    expect(readiness(brief, []).checks.every((c) => !c.pass)).toBe(true)
  })
  it('gives no number: only the checks, each pass or fail', () => {
    const r = readiness(brief, ready, { title: '', description: '' })
    expect(Object.keys(r).sort()).toEqual(['checks', 'scorer'])
    expect(r.checks.map((c) => [c.id, c.pass])).toEqual([
      ['answer_first', true],
      ['sections', true],
      ['question_headings', true],
      ['lists_or_tables', true],
      ['title_and_description', false],
    ])
    for (const c of r.checks) expect(Object.keys(c).sort()).toEqual(['about', 'fix', 'found', 'id', 'name', 'pass'])
  })
  it('explains every check, and gives a fix only when it fails', () => {
    for (const c of readiness(brief, []).checks) {
      expect(c.name && c.about && c.found && c.fix).toBeTruthy()
      expect(c.pass).toBe(false)
    }
    for (const c of readiness(brief, ready, good).checks) expect(c.fix).toBe('')
  })
})

describe('answers first', () => {
  it('passes a short opening paragraph that stands on its own', () => {
    expect(check('answer_first', ready)).toMatchObject({ pass: true, found: 'The opening paragraph has 18 words and comes before the first subheading.' })
  })
  it('skips the H1 and images before the opening paragraph', () => {
    expect(check('answer_first', [{ type: 'image', text: '' }, h(1, 'Title'), { type: 'image', text: '' }, p(answer)]).pass).toBe(true)
  })
  it('fails when a subheading comes first', () => {
    expect(check('answer_first', [h(1, 'Title'), h(2, 'Intro'), p(answer)])).toMatchObject({ pass: false, fix: 'Put a short answer above your first subheading' })
  })
  it('fails when a list comes first', () => {
    expect(check('answer_first', [h(1, 'Title'), li(answer)])).toMatchObject({ pass: false, found: 'The draft opens with a list, not a paragraph.' })
  })
  it(`wants ${ANSWER_WORDS.min} to ${ANSWER_WORDS.max} words, both ends included`, () => {
    const at = (n: number) => check('answer_first', [p(words(n))]).pass
    expect([ANSWER_WORDS.min - 1, ANSWER_WORDS.min, ANSWER_WORDS.max, ANSWER_WORDS.max + 1].map(at)).toEqual([false, true, true, false])
    expect(check('answer_first', [p(words(61))]).fix).toBe('Cut the opening to 60 words or fewer, or split it after the answer')
    expect(check('answer_first', [p('Feed it daily.')]).found).toBe('The opening paragraph has 3 words.')
  })
  it('fails an opening that leans on text the reader has not seen, in English', () => {
    const leaning = 'This is how you make one from flour and water at home in a week.'
    expect(check('answer_first', [p(leaning)])).toMatchObject({ pass: false, fix: 'Start the opening with the subject itself, so it reads on its own' })
    expect(check('answer_first', [p("It's flour and water left to ferment until wild yeast makes it rise.")]).pass).toBe(false)
    const french: Brief = { ...brief, locale: { ...brief.locale, language: 'fr' } }
    expect(check('answer_first', [p(leaning)], good, 0, french).pass).toBe(true)
  })
  it('does not take text above the H1 as the opening', () => {
    expect(check('answer_first', [p(answer), h(1, 'Sourdough starter'), h(2, 'Ingredients')])).toMatchObject({ pass: false, fix: 'Put a short answer above your first subheading' })
    expect(check('answer_first', [p(answer), h(1, 'Sourdough starter')])).toMatchObject({ pass: false, found: 'There is no opening paragraph yet.' })
    // With no H1 at all, the opening is the first block.
    expect(check('answer_first', [p(answer), h(2, 'Ingredients')]).pass).toBe(true)
  })
  it('fails a subheading anywhere before the opening, even above the H1', () => {
    expect(check('answer_first', [h(2, 'Ingredients'), h(1, 'Sourdough starter'), p(answer)])).toMatchObject({ pass: false, found: 'A subheading comes before the title.', fix: 'Move the subheading below the title, and put a short answer straight after the title' })
    // Doing what the fix says passes.
    expect(check('answer_first', [h(1, 'Sourdough starter'), p(answer), h(2, 'Ingredients')]).pass).toBe(true)
    expect(check('answer_first', [h(3, 'Note'), { type: 'image', text: '' }, h(1, 'Sourdough starter'), p(answer)]).pass).toBe(false)
  })
  it('fails a second H1 straight after the title', () => {
    expect(check('answer_first', [h(1, 'Starter'), h(1, 'Guide'), p(answer)])).toMatchObject({ pass: false, found: 'A second H1 comes straight after the title.', fix: 'Put a short answer straight after the title' })
    // An image between them changes nothing; blank blocks are not there at all.
    expect(check('answer_first', [h(1, 'Starter'), { type: 'image', text: '' }, p(' '), h(1, 'Guide'), p(answer)]).pass).toBe(false)
    expect(check('answer_first', [h(1, 'Starter'), { type: 'image', text: '' }, p(' '), p(answer)]).pass).toBe(true)
  })
  it('reads past opening quotation marks and brackets to the first word', () => {
    for (const lead of ['This', '“This', '"This', '‘This', '(This', '¡This']) {
      expect(check('answer_first', [p(`${lead} is an example of a sentence with ten words.`)]).pass, lead).toBe(false)
    }
    expect(check('answer_first', [p('“A sourdough starter is flour and water left to ferment until it rises.”')]).pass).toBe(true)
  })
  it('skips blank paragraphs before the opening', () => {
    expect(check('answer_first', [h(1, 'Title'), p('  '), p(answer)]).pass).toBe(true)
  })
  it('fails an empty draft', () => {
    expect(check('answer_first', [h(1, 'Title')])).toMatchObject({ pass: false, found: 'There is no opening paragraph yet.' })
  })
})

describe('sections', () => {
  it('passes two H2 sections, each with text under it', () => {
    expect(check('sections', ready)).toMatchObject({ pass: true, found: 'The draft has 2 H2 sections, each with text under it.' })
  })
  it('wants at least two', () => {
    expect(check('sections', [p(answer), h(2, 'One'), p('Text.')])).toMatchObject({ pass: false, found: 'The draft has 1 H2 section.', fix: 'Add 1 more H2 section, each with text under it' })
    expect(check('sections', [p(answer)]).fix).toBe('Add 2 more H2 sections, each with text under it')
  })
  it('names a section with nothing under it', () => {
    const r = check('sections', [h(2, 'One'), p('Text.'), h(2, 'Two'), { type: 'image', text: '' }, h(2, 'Three'), li('Item')])
    expect(r).toMatchObject({ pass: false, found: 'The draft has 3 H2 sections, 1 with nothing under it.', fix: 'Write something under "Two"' })
  })
  it('does not count blank blocks as text, whether passed in as blocks or read from a document', () => {
    const blank: Block[] = [h(2, 'One'), p(' '), h(2, 'Two'), p('')]
    expect(check('sections', blank)).toMatchObject({ pass: false, found: 'The draft has 2 H2 sections, 2 with nothing under them.' })
    expect(readiness(brief, blank)).toEqual(readiness(brief, blank.filter((b) => b.text.trim() !== '')))
  })
  it('counts text under an H3 inside the section', () => {
    expect(check('sections', [h(2, 'One'), h(3, 'Part'), p('Text.'), h(2, 'Two'), p('Text.')]).pass).toBe(true)
  })
  it('does not count text before the first H2 or after an H1 toward a section', () => {
    expect(check('sections', [p('Text.'), h(2, 'One'), h(1, 'Another title'), p('Text.'), h(2, 'Two'), p('Text.')])).toMatchObject({ pass: false, fix: 'Write something under "One"' })
  })
})

describe('a subheading above the title', () => {
  it('asks for it to move, whatever comes straight after the title', () => {
    for (const blocks of [
      [h(2, 'Ingredients'), h(1, 'Starter'), h(2, 'Method'), p(answer)],
      [p(answer), h(2, 'Ingredients'), h(1, 'Starter'), h(2, 'Method'), p(answer)],
      [h(2, 'Ingredients'), h(1, 'Starter'), p(answer), h(2, 'Method')],
    ]) {
      const c = check('answer_first', blocks)
      expect(c.pass).toBe(false)
      expect(c.fix).toBe('Move the subheading below the title, and put a short answer straight after the title')
    }
    expect(check('answer_first', [h(1, 'Starter'), p(answer), h(2, 'Method'), h(2, 'Feeding')]).pass).toBe(true)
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
