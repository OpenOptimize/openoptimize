import { describe, expect, it } from 'vitest'
import shared from '../../backend/tests/fixtures/slugs.json'
import { SLUG_MAX, savedSlug, slugOf, unusable } from '../src/lib/slug'

describe('slugs', () => {
  it('agrees with the server, which makes one for a page sent without', () => {
    // The same table is read by backend/tests/test_publishing_send.py.
    for (const [keyword, slug] of Object.entries(shared)) expect(slugOf(keyword)).toBe(slug)
  })
  it('makes a keyword into a slug', () => {
    expect(slugOf('Best Gutter Guards 2026')).toBe('best-gutter-guards-2026')
    expect(slugOf('  how to clean gutters?! ')).toBe('how-to-clean-gutters')
    expect(slugOf('')).toBe('')
  })
  it('keeps letters and digits of any script', () => {
    expect(slugOf('Café Münster')).toBe('café-münster')
    expect(slugOf('手作り 石鹸')).toBe('手作り-石鹸')
  })
  it('makes what is typed into a slug, with no hyphen at either end', () => {
    expect(savedSlug('Best Guards ')).toBe('best-guards')
    expect(savedSlug('--a  b--c')).toBe('a-b-c')
    expect(savedSlug('best-guards-')).toBe('best-guards')
  })
  it('knows when nothing typed can be part of a slug', () => {
    expect(unusable('!!!')).toBe(true)
    expect(unusable('')).toBe(false)
    expect(unusable('   ')).toBe(true)
    expect(unusable('-')).toBe(true)
    expect(unusable('ok')).toBe(false)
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
    for (const made of [savedSlug(long), slugOf(long)]) {
      expect(Array.from(made).length).toBeLessThanOrEqual(SLUG_MAX)
      expect(made).not.toMatch(/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/)
    }
  })
})

