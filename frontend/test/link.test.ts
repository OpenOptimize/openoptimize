import { describe, expect, it } from 'vitest'
import { linkAddress } from '../src/lib/link'

describe('linkAddress', () => {
  it('keeps full web, mail and phone addresses', () => {
    expect(linkAddress(' https://example.com/a?b=1 ')).toBe('https://example.com/a?b=1')
    expect(linkAddress('mailto:hello@example.com')).toBe('mailto:hello@example.com')
    expect(linkAddress('tel:+61400000000')).toBe('tel:+61400000000')
  })

  it('fills in what was left off', () => {
    expect(linkAddress('example.com/guide')).toBe('https://example.com/guide')
    expect(linkAddress('example.com:8080/guide')).toBe('https://example.com:8080/guide')
    expect(linkAddress('hello@example.com')).toBe('mailto:hello@example.com')
  })

  it('keeps links within the same site or page', () => {
    expect(linkAddress('/pricing')).toBe('/pricing')
    expect(linkAddress('#costs')).toBe('#costs')
  })

  it('refuses addresses that could run code, and things that are not addresses', () => {
    expect(linkAddress('javascript:alert(1)')).toBeNull()
    expect(linkAddress('data:text/html,<b>x</b>')).toBeNull()
    expect(linkAddress('two words')).toBeNull()
    expect(linkAddress('word')).toBeNull()
    expect(linkAddress('  ')).toBeNull()
  })
})
