import { describe, expect, it } from 'vitest'
import { blocksOf, lineOf } from '../src/lib/page-changes'
import type { PageSaid } from '../src/lib/types'

const said = (more: Partial<PageSaid>): PageSaid => ({ address: 'https://example.com/a', blocked: false, status: 200, redirect: '', title: '', description: '', headings: [], words: 0, text: '', links: [], canonical: '', robots: '', ...more })

describe('what changed on a page', () => {
  it('pairs a paragraph with the one it was edited from, and counts those left alone', () => {
    const was = said({ text: 'One stays here.\n\nThe old price is ten dollars a month.\n\nThis goes away entirely.\n\nLast.' })
    const is = said({ text: 'One stays here.\n\nThe new price is twelve dollars a month.\n\nSomething else is said now.\n\nLast.' })
    expect(blocksOf(was, is, 'text')).toEqual([
      { same: 1 },
      { was: 'The old price is ten dollars a month.', is: 'The new price is twelve dollars a month.' },
      { was: null, is: 'Something else is said now.' },
      { was: 'This goes away entirely.', is: null },
      { same: 1 },
    ])
  })
  it('is quick on a long page rewritten from end to end', () => {
    const page = (word: string) => said({ text: Array.from({ length: 2000 }, (_, n) => `${word}${n} ${word}a ${word}b ${word}c ${word}d`).join('\n\n') })
    const start = performance.now()
    expect(blocksOf(page('old'), page('new'), 'text')).toHaveLength(4000)
    expect(performance.now() - start).toBeLessThan(2000)
  })
  it('shows a heading whose level changed, and a link that went', () => {
    expect(blocksOf(said({ headings: [[2, 'Prices']] }), said({ headings: [[3, 'Prices']] }), 'headings')).toEqual([{ was: 'H2 Prices', is: 'H3 Prices' }])
    expect(blocksOf(said({ links: [['https://example.com/b', 'More']] }), said({}), 'links')).toEqual([{ was: 'More → https://example.com/b', is: null }])
  })
  it('tells what isn’t known from what isn’t there', () => {
    expect([lineOf(said({ status: null }), 'status'), lineOf(said({}), 'canonical'), lineOf(said({}), 'title')]).toEqual(['Not known', 'None', 'Empty'])
  })
})
