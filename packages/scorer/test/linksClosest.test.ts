import { describe, expect, it } from 'vitest'
import { closestPages, sharesWords, wordsToFind } from '../src/index.ts'

const of = (words: string, ...titles: string[]) => closestPages(words, titles.map((title) => ({ title }))).map((p) => p.title)

describe('pages for words a writer selected', () => {
  it('puts the titles with most of the words first, whatever their form', () => {
    expect(of('the gutter guard', 'Roof ladders', 'Cleaning gutters', 'Gutter guards and downpipes', 'Gutter guards')).toEqual([
      'Gutter guards', 'Gutter guards and downpipes', 'Cleaning gutters', 'Roof ladders',
    ])
  })

  it('gives the words to look pages up by', () => {
    expect(wordsToFind('the contact us,')).toEqual(['contact'])
    expect(wordsToFind('“Downspout repairs”')).toEqual(['downspout', 'repair'])
    expect(wordsToFind('Batteries and more batteries')).toEqual(['batter', 'more'])
    expect(wordsToFind('café')).toEqual(['cafe', 'café'])
    expect(wordsToFind('Straße')).toEqual(['straße'])
    expect(wordsToFind('boxes')).toEqual(['box'])
    expect(wordsToFind('of the')).toEqual([])
  })

  it('uses general words and years when there are no others', () => {
    expect(wordsToFind('the price guide')).toEqual(['price', 'guide'])
    expect(wordsToFind('gutter price guide')).toEqual(['gutter'])
    expect(wordsToFind('2025')).toEqual(['2025'])
    expect(sharesWords('2025', 'Rebates 2025')).toBe(true)
    expect(of('price guide', 'Gutter guards', 'Gutter price guide', 'Price guide')).toEqual(['Price guide', 'Gutter price guide', 'Gutter guards'])
  })

  it('says whether a title has any of the words', () => {
    expect(sharesWords('downspout repairs', 'Downspout repair in Perth')).toBe(true)
    expect(sharesWords('downspout repairs', 'Contact us')).toBe(false)
  })

  it('keeps the order it was given for ties, and for words that say nothing', () => {
    expect(of('of the', 'B', 'A')).toEqual(['B', 'A'])
    expect(of('sourdough', 'Rye bread for beginners', 'Oats')).toEqual(['Rye bread for beginners', 'Oats'])
  })
})
