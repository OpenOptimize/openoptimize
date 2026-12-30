import { describe, expect, it } from 'vitest'
import { closestPages, sharesWords, wordsToFind } from '../src/index.ts'

const of = (words: string, ...titles: string[]) => closestPages(words, titles.map((title) => ({ title }))).map((p) => p.title)

describe('pages for words a writer selected', () => {
  it('puts the titles with most of the words first, whatever their form', () => {
    expect(of('the gutter guard', 'Roof ladders', 'Cleaning gutters', 'Gutter guards and downpipes', 'Gutter guards')).toEqual([
      'Gutter guards', 'Gutter guards and downpipes', 'Cleaning gutters', 'Roof ladders',
    ])
  })

  it('gives the words to look pages up by, in each form', () => {
    expect(wordsToFind('the contact us,')).toEqual(['contact|contacts'])
    const forms = (word: string) => wordsToFind(word).flatMap((w) => w.split('|'))
    for (const [word, ...titles] of [
      ['“repairs”', 'repair', 'repairs'], ['batteries', 'battery', 'batteries'], ['battery', 'battery', 'batteries'], ['boxes', 'box', 'boxes'], ['box', 'box', 'boxes'],
      ['fences', 'fence', 'fences'], ['houses', 'house', 'houses'], ['shoes', 'shoe', 'shoes'], ['cookies', 'cookie', 'cookies'], ['café', 'cafe', 'café'], ['Straße', 'straße'],
    ] as const) expect(forms(word), word).toEqual(expect.arrayContaining([...titles]))
    expect(forms('fences')).not.toContain('fenc')
    expect(wordsToFind('Gutter gutters')).toHaveLength(1)
    expect(wordsToFind('of the')).toEqual([])
  })

  it('knows a word in a title by any of its forms, as the look-up does', () => {
    for (const [words, title] of [
      ['boxes', 'Box hire'], ['box', 'Boxes for hire'], ['businesses', 'Business insurance'], ['classes', 'Class times'], ['watches', 'Watch repair'], ['cookies', 'Cookie policy'], ['batteries', 'Battery care'],
    ] as const) {
      expect(sharesWords(words, title), words).toBe(true)
      expect(of(words, 'Gutter guards', title)[0]).toBe(title)
      const forms = wordsToFind(words)[0]!.split('|')
      expect(title.toLowerCase().split(' ').some((w) => forms.includes(w)), words).toBe(true)
    }
    expect(sharesWords('car', 'Care homes')).toBe(false)
    expect(of('box boxes hire', 'Box', 'Hire a box')).toEqual(['Hire a box', 'Box'])
    expect(wordsToFind('boxes and a box')).toHaveLength(1)
    expect(of('boxes, a box and gutters for hire', 'Box', 'Gutter hire')).toEqual(['Gutter hire', 'Box'])
  })

  it('uses general words and years when there are no others', () => {
    expect(wordsToFind('the price guide')).toHaveLength(2)
    expect(wordsToFind('gutter price guide')).toHaveLength(1)
    expect(wordsToFind('2025')[0]).toMatch(/^2025\b/)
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
