import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { ANSWERS, QUOTES } from '../e2e/ai-answers'
import { FACTS } from '../e2e/mock-api'
import { FactAnswers, HowFound } from '../src/components/FactSources'
import { PagesPanel } from '../src/components/Pages'
import { answersOf, citedBy, howFound, pageKey, plainAnswer, saidBy } from '../src/lib/answers'

const withAi = (ai: unknown) => ({ keyword: 'how to clean gutters', locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-22T00:00:00Z', competitors: [], ai }) as unknown as Brief
const brief = withAi({ facts: FACTS, samples: ANSWERS, failed: [{ id: 'gemini-4', error: 'x' }, { id: 'claude-1', error: 'x' }] })

describe('comparing addresses', () => {
  const same = (a: string, b: string) => pageKey(a) === pageKey(b)
  it('ignores what does not change the page', () => {
    for (const other of ['http://site.example/a', 'https://www.site.example/a/', 'https://SITE.example/a#part', 'https://site.example/a?utm_source=chatgpt.com&srsltid=x', 'https://site.example/a/?gclid=1#:~:text=b']) {
      expect(same(other, 'https://site.example/a')).toBe(true)
    }
    expect(same('https://site.example', 'https://site.example/')).toBe(true)
    expect(same('https://site.example/?b=2&a=1&fbclid=z', 'https://site.example/?a=1&b=2')).toBe(true)
  })
  it('keeps apart pages that differ', () => {
    for (const other of ['https://site.example/A', 'https://site.example/a?id=2', 'https://blog.site.example/a', 'https://site.example/a/b', 'https://site.example:8080/a', 'https://wwwsite.example/a']) {
      expect(same(other, 'https://site.example/a')).toBe(false)
    }
  })
  it('gives no key to what is not a web page', () => {
    for (const bad of ['javascript:alert(1)', 'data:text/html,x', '/a', '', 'site.example']) expect(pageKey(bad)).toBeNull()
  })
})

describe('the answers behind a fact', () => {
  it('lists each answer with its words and the pages it cited, once each', () => {
    const said = saidBy(brief, [FACTS[4]!.text])
    expect(said.map((a) => [a.engine, a.n, a.quotes])).toEqual([
      ['AI Mode', null, [QUOTES.ai_mode]], ['ChatGPT', 1, [QUOTES['chat_gpt-1']]], ['ChatGPT', 3, [QUOTES['chat_gpt-3']]], ['Gemini', 1, [QUOTES['gemini-1']]],
    ])
    expect(said[0]!.cited).toHaveLength(1)
    // A page with no title is shown by its address, and what is not a web page is left out.
    expect(said[1]!.cited.map((c) => c.title)).toEqual(['Page 2', ''])
  })
  it('joins the answers of every fact in a point', () => {
    expect(saidBy(brief, [FACTS[4]!.text, FACTS[2]!.text]).map((a) => a.id)).toEqual(['ai_mode', 'chat_gpt-1', 'chat_gpt-2', 'chat_gpt-3', 'gemini-1'])
  })
  it('shows outside text as text and links only web pages', () => {
    const html = renderToStaticMarkup(<FactAnswers id="a" said={saidBy(brief, [FACTS[4]!.text])} />)
    expect(html).toContain('“&lt;b&gt;Scoop&lt;/b&gt; leaves out with a trowel.”')
    expect(html).not.toContain('javascript:')
    expect([...html.matchAll(/<a [^>]*>/g)].every(([a]) => a.includes('rel="noreferrer noopener"') && /href="https?:/.test(a))).toBe(true)
    expect(html).toContain('Pages this answer cited')
    expect(html).toContain('This answer cited no pages.')
    expect(html.replace(/<[^>]+>/g, ' ')).not.toMatch(/source/i)
  })
  it('reads an answer without its markdown', () => {
    expect(plainAnswer(ANSWERS[2]!.id === 'chat_gpt-1' && 'text' in ANSWERS[2]! ? ANSWERS[2].text : '')).toBe('Cleaning gutters\n\n• Scoop the leaves out by hand.\n• See this guide.')
  })
})

describe('how the facts were found', () => {
  it('counts what was asked and what came back, from the brief', () => {
    expect(howFound(brief)).toEqual({
      engines: [
        { engine: 'AI Overview', asked: null, answered: 1 }, { engine: 'AI Mode', asked: 1, answered: 1 }, { engine: 'ChatGPT', asked: 3, answered: 3 },
        { engine: 'Gemini', asked: 4, answered: 3 }, { engine: 'Perplexity', asked: 1, answered: 1 }, { engine: 'Claude', asked: 1, answered: 0 },
      ],
      answers: 9, from: '2026-12-20T04:00:00Z', to: '2026-12-20T04:00:00Z',
    })
    const html = renderToStaticMarkup(<HowFound brief={brief} />)
    for (const words of ['“how to clean gutters”, in Australia', 'The answers are from 20 Dec', 'Asked 4 times, 3 answers', 'Asked once, no answers', '9 answers came back']) expect(html).toContain(words)
  })
  it('gives the build date when the answers have none, and is absent when nothing was asked', () => {
    expect(renderToStaticMarkup(<HowFound brief={withAi({ samples: [{ id: 'gemini-1' }] })} />)).toContain('The brief was built on 22 Dec')
    for (const ai of [undefined, null, [], {}, { samples: 'x', failed: 3 }, { samples: [null, {}, { id: 4 }] }]) {
      expect(renderToStaticMarkup(<HowFound brief={withAi(ai)} />)).toBe('')
      expect(answersOf(withAi(ai))).toEqual([])
      expect(saidBy(withAi(ai), ['x'])).toEqual([])
    }
  })
})

describe('ranking pages that answers cite', () => {
  it('names each product once', () => {
    expect(citedBy(brief, 'https://site1.example/')).toEqual(['AI Overview', 'AI Mode'])
    expect(citedBy(brief, 'https://site3.example/')).toEqual([])
    expect(citedBy(brief, 'not an address')).toEqual([])
  })
  it('marks them in the Pages view', () => {
    const page = (rank: number) => ({ rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: '', words: 900, subheadings: 2, excluded: null, score: 60 })
    const html = renderToStaticMarkup(<PagesPanel brief={{ ...brief, competitors: [page(1), page(2), page(3)] }} error="" rebuild={async () => {}} />)
    expect(html.match(/Cited by [^<]*/g)).toEqual(['Cited by AI Overview and AI Mode', 'Cited by ChatGPT'])
  })
})
