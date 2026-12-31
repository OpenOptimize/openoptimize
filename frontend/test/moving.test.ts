import { describe, expect, it } from 'vitest'
import { moving, wantedFor } from '@/lib/publish'

describe('moving', () => {
  it.each([
    ['https://example.com/guides/old/', 'https://example.com/guides/new/'],
    ['https://example.com/old/old.html', 'https://example.com/old/new.html'],
  ])('says where %s would go', (link, now) => {
    expect(moving(link, 'old', 'new')).toEqual({ was: link, now })
  })
  it.each(['https://example.com/?p=4', 'https://example.com/archives/4', 'https://old/other/'])('says nothing for %s, which has no slug in it', (link) => {
    expect(moving(link, 'old', 'new')).toBeNull()
  })
  it('says nothing when the slug stays', () => {
    expect(moving('https://example.com/old/', 'old', 'old')).toBeNull()
    expect(moving('https://example.com/old/', 'old', '')).toBeNull()
  })
})

describe('wantedFor', () => {
  it('keeps a page waiting for review, unless a status was picked', () => {
    expect(wantedFor('draft', false, 'pending')).toBe('pending')
    expect(wantedFor('draft', true, 'pending')).toBe('draft')
    expect(wantedFor('publish', false, 'pending')).toBe('publish')
  })
})
