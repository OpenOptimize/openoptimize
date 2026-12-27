import { describe, expect, it } from 'vitest'
import { LONG_SENTENCE, reading, score, sentencesOf, type Block, type Brief } from '../src/index.ts'
import { syllables } from '../src/reading.ts'
import { brief } from './fixture.ts'

const p = (text: string): Block => ({ type: 'p', text })
const words = (n: number) => Array.from({ length: n }, (_, i) => `Word${i}`).join(' ')

describe('sentencesOf', () => {
  it('ends a sentence at . ! ? followed by space, and at the end of the block', () => {
    expect(sentencesOf('Feed it daily. Use flour! Is it bubbling? Good')).toEqual(['Feed it daily.', 'Use flour!', 'Is it bubbling?', 'Good'])
  })
  it('does not split a decimal, an address or a lower-case continuation', () => {
    expect(sentencesOf('Feed it 3.5 times at example.com, e.g. on Monday.')).toHaveLength(1)
  })
  it('keeps closing quotes and brackets with the sentence they close', () => {
    expect(sentencesOf('He said "stop." Then he left.')).toEqual(['He said "stop."', 'Then he left.'])
  })
  it('ends a sentence at a line break', () => {
    expect(sentencesOf('First line\nSecond line')).toEqual(['First line', 'Second line'])
  })
  it('splits after a full-width stop with no space', () => {
    expect(sentencesOf('一句。两句。')).toEqual(['一句。', '两句。'])
  })
  it('gets through a run of mixed stops', () => {
    expect(sentencesOf('準備完了！？次。')).toEqual(['準備完了！？', '次。'])
    expect(sentencesOf('Really?!… Yes.')).toEqual(['Really?!…', 'Yes.'])
  })
  it('keeps corner brackets and German opening quotes with their sentence', () => {
    expect(reading([p('「準備完了！」')]).sentences).toBe(1)
    expect(sentencesOf('Use e.g. „rye flour“ here.')).toHaveLength(1)
  })
  it('ends a sentence at a Unicode line or paragraph separator', () => {
    expect(sentencesOf('Add flour\u2028Stir well.')).toEqual(['Add flour', 'Stir well.'])
  })
  it('reads French and German guillemets either way round', () => {
    expect(sentencesOf('« Tu viens ? » demanda-t-elle.')).toHaveLength(1)
    expect(sentencesOf('« Tu viens\u00a0? »\u00a0Oui.')).toHaveLength(2)
    expect(sentencesOf('Er ging. »Komm zurück!«')).toEqual(['Er ging.', '»Komm zurück!«'])
    expect(sentencesOf('Er ging. »‚Nein‘ ist keine Antwort.«')).toHaveLength(2)
    expect(sentencesOf('Verwenden Sie ggf. »feines Mehl«.')).toHaveLength(1)
    expect(sentencesOf('— ¿Vienes? —preguntó Ana.')).toHaveLength(1)
    expect(sentencesOf('The patch is ready. @alice will test it.')).toHaveLength(2)
    expect(sentencesOf('Wait . . . what happened?')).toHaveLength(1)
    expect(sentencesOf('Wait . . . Then go.')).toHaveLength(2)
    expect(sentencesOf('Wait .\u00A0.\u00A0. what happened?')).toHaveLength(1)
    expect(sentencesOf('Wait .\u2009.\u2009. what happened?')).toHaveLength(1)
    expect(sentencesOf('Wait .  .  . what happened?')).toHaveLength(1)
    expect(sentencesOf('Wait .  .  . Then go.')).toHaveLength(2)
    expect(sentencesOf('I thought it was over.  ...Was it?')).toHaveLength(2)
    expect(sentencesOf('I thought it was over. ...Was it?')).toHaveLength(2)
    expect(sentencesOf('« Vous pensez . . . ? » demanda-t-elle.')).toHaveLength(1)
    expect(sentencesOf('À la question « Tu viens… ? », elle a répondu oui.')).toHaveLength(1)
    expect(sentencesOf('Ajoutez le texte [« Prêt ? »] au formulaire.')).toHaveLength(1)
    expect(sentencesOf('We use C#. .NET is great.')).toHaveLength(2)
    expect(sentencesOf('It works. .5 mm is the gap.')).toHaveLength(2)
    expect(sentencesOf('Wait . . .? Yes.')).toHaveLength(2)
    expect(sentencesOf('Done.\r\nNext.')).toEqual(['Done.', 'Next.'])
    expect(sentencesOf('Done.\n\nNext.')).toEqual(['Done.', 'Next.'])
    expect(sentencesOf('Il a dit « Prêt ? ». Puis il est parti.')).toHaveLength(2)
    expect(sentencesOf('Vraiment ... ? Oui.')).toHaveLength(2)
    expect(sentencesOf('Sie fragte: »Kommst du?« Dann wartete sie.')).toEqual(['Sie fragte: »Kommst du?«', 'Dann wartete sie.'])
  })
  it('keeps a German closing quote with its sentence', () => {
    expect(sentencesOf('Er sagte: „Es ist fertig.“ Dann ging er.')).toEqual(['Er sagte: „Es ist fertig.“', 'Dann ging er.'])
  })
  it('ends a sentence at a full-width stop whatever follows it', () => {
    expect(sentencesOf('Try this。then stir.')).toHaveLength(2)
    expect(sentencesOf('Try this?！”Next step.')).toHaveLength(2)
  })
  it('looks past an opening quote or bracket, and space inside it, for a lower-case continuation', () => {
    expect(sentencesOf('Use e.g. [ rye flour ] for this.')).toHaveLength(1)
    expect(sentencesOf('Use e.g. “rye flour” for this.')).toHaveLength(1)
    expect(sentencesOf('He stopped. “Then go.”')).toEqual(['He stopped.', '“Then go.”'])
  })
  it('treats any space within a line alike, no-break ones included', () => {
    for (const space of [' ', '\u00a0', '\u202f', '\u2009', '\t']) {
      expect(sentencesOf(`Feed it daily.${space}Use rye flour.`)).toHaveLength(2)
    }
  })
})

describe('reading', () => {
  it('reads only paragraphs', () => {
    const r = reading([
      { type: 'h1', text: 'A long title that is not a sentence' },
      { type: 'h2', text: 'A heading' },
      { type: 'li', text: 'Rye flour' },
      { type: 'other', text: 'A table cell' },
      { type: 'image', text: '' },
      p('One two three. Four five.'),
      { type: 'quote', text: 'Patience is the main ingredient.' },
    ])
    expect(r).toEqual({ sentences: 2, words: 5, long: 0, average: 2.5, longShare: 0, grade: expect.any(Number) })
  })
  it('counts a sentence of more than the mark as long, and one at the mark as not', () => {
    const r = reading([p(`${words(LONG_SENTENCE)}. ${words(LONG_SENTENCE + 1)}.`)])
    expect(r.long).toBe(1)
    expect(r.longShare).toBe(0.5)
  })
  it('skips pieces with no words and gives zeros for no sentences', () => {
    expect(reading([p('... !!')])).toEqual({ sentences: 0, words: 0, long: 0, average: 0, longShare: 0, grade: expect.any(Number) })
    expect(reading([p('。')]).sentences).toBe(0)
    expect(reading([p('«…»')]).sentences).toBe(0)
    expect(reading([p('“Isn’t it?”')]).words).toBe(2)
    expect(reading([p('Wait… Then stir。')])).toMatchObject({ sentences: 2, words: 3 })
    expect(reading([])).toEqual({ sentences: 0, words: 0, long: 0, average: 0, longShare: 0, grade: expect.any(Number) })
    expect(reading([{ type: 'p', text: null as unknown as string }]).sentences).toBe(0)
    expect(reading([null as unknown as Block]).sentences).toBe(0)
  })
  it('counts words as the word count does', () => {
    const blocks = [p("Isn't it all-purpose flour? Yes.")]
    expect(reading(blocks).words).toBe(score(brief, blocks).words)
  })
})

// Pinned from scorer 0.5.0, before sentence length was measured: the same
// brief and draft must score exactly as they did then.
describe('the reading grade', () => {
  it('counts syllables by rule', () => {
    const said = { the: 1, camera: 3, charged: 1, needed: 2, houses: 2, table: 2, area: 3, idea: 3, station: 2, radio: 3, being: 2, create: 2, something: 2, every: 2, movement: 2, element: 3, wireless: 2, video: 3, quiet: 2, australia: 4, great: 1, '240V': 1 }
    expect(Object.fromEntries(Object.keys(said).map((w) => [w, syllables(w)]))).toEqual(said)
  })
  it('is Flesch-Kincaid, and never under 0', () => {
    // 6 words in one sentence. By syllable: 1 + 3 + 2 + 2 + 2 + 3.
    expect(reading([p('The camera needed something every idea.')]).grade).toBeCloseTo(0.39 * 6 + (11.8 * 13) / 6 - 15.59, 5)
    expect(reading([p('The cat sat.')]).grade).toBe(0)
  })
})

describe('the content score is unchanged', () => {
  const draft: Block[] = [
    { type: 'h1', text: 'How to make a sourdough starter at home' },
    p('A sourdough starter is flour and water left to ferment. It takes about a week, e.g. seven days, before it is ready to bake with and you will need to feed it every day at roughly the same time so that the yeast and bacteria settle into a rhythm that you can rely on.'),
    { type: 'h2', text: 'Feeding your starter' },
    p('Feed it daily. Use 50 g of flour and 50 g of water! Is it bubbling? Good.'),
    { type: 'li', text: 'Rye flour' },
    { type: 'quote', text: 'Patience is the main ingredient.' },
    { type: 'h2', text: 'Storing it' },
    p('Keep it in the fridge between bakes, and feed it 3.5 times a week.'),
  ]

  it('scores a fixed draft as scorer 0.5.0 did', () => {
    const r = score(brief, draft)
    expect(r.score).toBe(89)
    expect(r.coverage).toBe(0.9166666666666666)
    expect(r.usage).toBe(0.75)
    expect(r.structure).toBe(1)
    expect(r.terms.map((t) => [t.count, t.status, t.gain])).toEqual([[2, 'low', 10.83333333333333], [4, 'ok', 0], [3, 'ok', 0]])
    expect([r.words, r.subheadings, r.paragraphs, r.images]).toEqual([107, 2, 3, 0])
    expect(r.actions.map((a) => a.id)).toEqual(['sourdough-starter'])
  })

  it('measures the draft without the brief having a guide', () => {
    expect(score(brief, draft).reading).toEqual({ sentences: 7, words: 87, long: 1, average: 87 / 7, longShare: 1 / 7, grade: expect.any(Number) })
  })

  it('scores the same whether or not the brief has a reading guide', () => {
    const guided: Brief = { ...brief, reading: { average: { min: 1, max: 2 }, long: { min: 0, max: 0 } } }
    expect(score(guided, draft)).toEqual(score(brief, draft))
  })
})
