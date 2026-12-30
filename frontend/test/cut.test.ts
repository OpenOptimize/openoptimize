import { describe, expect, it } from 'vitest'
import { cutTo } from '../src/lib/cut'

describe('a title or description cut as a search result cuts it', () => {
  it('leaves one that fits, to the last character', () => {
    expect(cutTo('Clean your gutters', 18)).toBe('Clean your gutters')
    expect(cutTo('  Clean   your gutters ', 18)).toBe('Clean your gutters')
    expect(cutTo('', 18)).toBe('')
  })
  it('cuts a longer one after a whole word', () => {
    expect(cutTo('Clean your gutters', 17)).toBe('Clean your ...')
    expect(cutTo('Clean your gutters today', 18)).toBe('Clean your gutters ...')
    expect(cutTo('Clean your gutters today', 19)).toBe('Clean your gutters ...')
  })
  it('drops a comma or divider left before the dots', () => {
    expect(cutTo('Gutter guide, the lot', 14)).toBe('Gutter guide ...')
    expect(cutTo('Gutter guide | Example', 15)).toBe('Gutter guide ...')
    expect(cutTo('Clean them. Then rest', 13)).toBe('Clean them ...')
  })
  it('keeps a flag or a joined emoji whole', () => {
    expect(cutTo('🇦🇺🇦🇺🇦🇺', 3)).toBe('🇦🇺 ...')
    expect(cutTo('👩‍🌾👩‍🌾', 4)).toBe('👩‍🌾 ...')
  })
  it('cuts text with no spaces where it stands, and never through an emoji', () => {
    expect(cutTo('a'.repeat(30), 10)).toBe(`${'a'.repeat(10)} ...`)
    expect(cutTo('😀'.repeat(5), 3)).toBe('😀😀😀 ...')
  })
})
