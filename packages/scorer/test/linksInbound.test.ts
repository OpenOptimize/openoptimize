import { describe, expect, it } from 'vitest'
import { inboundLinks, inboundTarget, type Block, type SitePage } from '../src/index.ts'

const page = (address: string, title: string, keyword?: string): SitePage => ({
  address,
  title,
  profile: { anchors: [{ text: title, sources: ['title', 'h1'] }] },
  ...(keyword ? { keyword: { text: keyword } } : {}),
})

const site = [page('https://example.com/gutter-guards', 'Gutter guard installation', 'gutter guards'), page('https://example.com/roofing', 'Roof repairs')]
const text = (...paragraphs: string[]): Block[] => paragraphs.map((p) => ({ type: 'p', text: p }))

describe('pages that could link to a page', () => {
  const target = inboundTarget(site[0]!, site)!

  it('takes its phrases from the keyword, title and address alone', () => {
    expect(target.phrases.map((p) => p.text.toLowerCase())).toEqual(['gutter guard installation', 'gutter guards'])
    expect(target.shared).toEqual([])
  })

  it('gives the sentence and the words as they are written', () => {
    const found = inboundLinks(target, [{ address: 'https://example.com/leaves', blocks: text('Autumn is hard on roofs. A good gutter guard keeps leaves out.') }])
    expect(found).toEqual([
      { address: 'https://example.com/leaves', phrase: 'gutter guards', source: 'keyword', words: 'gutter guard', sentence: 'A good gutter guard keeps leaves out.' },
    ])
  })

  it('passes over the page itself, headings, and words that are a link already', () => {
    const pages = [
      { address: 'https://www.example.com/gutter-guards/', blocks: text('Our gutter guards.') },
      { address: 'https://example.com/a', blocks: [{ type: 'h2', text: 'Gutter guards' } as Block] },
      { address: 'https://example.com/b', blocks: text('See these gutter guards today.'), anchors: ['gutter guards'] },
      { address: 'https://example.com/c', blocks: text('Nothing about it.') },
    ]
    expect(inboundLinks(target, pages)).toEqual([])
  })

  it('finds a page that is not published yet by what the draft calls itself', () => {
    const draft = page('https://draft.invalid/', 'Downpipe cleaning', 'downpipe cleaning')
    const planned = inboundTarget(draft, site)!
    const found = inboundLinks(planned, [{ address: 'https://example.com/roofing', blocks: text('We also do downpipe cleaning in spring.') }])
    expect(found.map((m) => m.words)).toEqual(['downpipe cleaning'])
  })

  it('is the same every time', () => {
    expect(inboundTarget(site[0]!, [...site].reverse())).toEqual(target)
  })
})
