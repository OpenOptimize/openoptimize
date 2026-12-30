import { describe, expect, it } from 'vitest'
import { closestPages } from '../src/index.ts'

const of = (words: string, ...titles: string[]) => closestPages(words, titles.map((title) => ({ title }))).map((p) => p.title)

describe('pages for words a writer selected', () => {
  it('puts the titles with most of the words first, whatever their form', () => {
    expect(of('the gutter guard', 'Roof ladders', 'Cleaning gutters', 'Gutter guards and downpipes', 'Gutter guards')).toEqual([
      'Gutter guards', 'Gutter guards and downpipes', 'Cleaning gutters', 'Roof ladders',
    ])
  })

  it('keeps the order it was given for ties, and for words that say nothing', () => {
    expect(of('of the', 'B', 'A')).toEqual(['B', 'A'])
    expect(of('sourdough', 'Rye bread for beginners', 'Oats')).toEqual(['Rye bread for beginners', 'Oats'])
  })
})
