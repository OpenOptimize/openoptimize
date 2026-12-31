import { describe, expect, it } from 'vitest'
import type { SendChoice } from '@/lib/types'
import { kindOf, moving, wantedFor } from '@/lib/publish'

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

describe('kindOf', () => {
  const to = (name: string, singular?: string) => ({ post_types: [{ type: 'page', name, singular, taxonomies: [], can_publish: true }] }) as unknown as SendChoice
  it('uses the word WordPress has for one, and what it can without it', () => {
    expect(kindOf(to('Páginas', 'Página'), 'page')).toBe('Página')
    expect(kindOf(to('Pages'), 'page')).toBe('Page')
    expect(kindOf(to('Páginas'), 'page')).toBe('Páginas')
    expect(kindOf(to('Pages'), 'post')).toBe('Post')
    expect(kindOf(to('Pages'), 'recipe')).toBe('recipe')
  })
})
