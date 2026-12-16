import { describe, expect, it } from 'vitest'
import { parseShareLink } from '../src/share-link'

describe('parseShareLink', () => {
  it('accepts https and localhost share links with optional trailing slash or spaces', () => {
    expect(parseShareLink('  https://briefs.example.com/s/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN/  ')).toEqual({
      origin: 'https://briefs.example.com',
      token: 'qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN',
      canonicalUrl: 'https://briefs.example.com/s/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN',
      host: 'briefs.example.com',
    })

    expect(parseShareLink('http://localhost:8000/s/abcDEF_0123456789-xyz')).toEqual({
      origin: 'http://localhost:8000',
      token: 'abcDEF_0123456789-xyz',
      canonicalUrl: 'http://localhost:8000/s/abcDEF_0123456789-xyz',
      host: 'localhost:8000',
    })
  })

  it('rejects non-http schemes, credentials, wrong paths and short tokens', () => {
    expect(parseShareLink('')).toBeNull()
    expect(parseShareLink('javascript:alert(1)')).toBeNull()
    expect(parseShareLink('ftp://example.com/s/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN')).toBeNull()
    expect(parseShareLink('https://user:pass@example.com/s/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN')).toBeNull()
    expect(parseShareLink('https://example.com/briefs/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN')).toBeNull()
    expect(parseShareLink('https://example.com/s/too-short')).toBeNull()
    expect(parseShareLink('https://example.com/s/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN/extra')).toBeNull()
  })
})
