import { describe, expect, it } from 'vitest'
import { SLUG_MAX, savedSlug, slugOf, typedSlug } from '../src/lib/slug'

describe('slugs', () => {
  it('makes a keyword into a slug', () => {
    expect(slugOf('Best Gutter Guards 2026')).toBe('best-gutter-guards-2026')
    expect(slugOf('  how to clean gutters?! ')).toBe('how-to-clean-gutters')
    expect(slugOf('')).toBe('')
  })
  it('keeps letters and digits of any script', () => {
    expect(slugOf('Café Münster')).toBe('café-münster')
    expect(slugOf('手作り 石鹸')).toBe('手作り-石鹸')
  })
  it('keeps what is typed in step with the rules, and a trailing hyphen while the next word comes', () => {
    expect(typedSlug('Best Guards ')).toBe('best-guards-')
    expect(typedSlug('--a  b--c')).toBe('a-b-c')
    expect(savedSlug('best-guards-')).toBe('best-guards')
  })
  it('drops characters that are not letters or digits, and a part that starts on a bare mark', () => {
    expect(savedSlug('½ cup')).toBe('cup')
    expect(savedSlug('a-\u0301b')).toBe('a-b')
  })
  it('stays inside the limit, cutting at a part', () => {
    const long = Array.from({ length: 80 }, () => 'word').join(' ')
    const made = slugOf(long)
    expect(made.length).toBeLessThanOrEqual(SLUG_MAX)
    expect(made.endsWith('-')).toBe(false)
  })
})

describe('slugs outside the basic plane', () => {
  it('never cuts a character in half at the limit', () => {
    const long = `a${'𠀀'.repeat(SLUG_MAX)}`
    for (const made of [typedSlug(long), savedSlug(long), slugOf(long)]) {
      expect(Array.from(made).length).toBeLessThanOrEqual(SLUG_MAX)
      expect(made).not.toMatch(/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/)
    }
  })
})

it('says when an edit would push the end of the slug off', async () => {
  const { tooLong } = await import('../src/lib/slug')
  expect(tooLong('a'.repeat(SLUG_MAX))).toBe(false)
  expect(tooLong('a'.repeat(SLUG_MAX + 1))).toBe(true)
})
