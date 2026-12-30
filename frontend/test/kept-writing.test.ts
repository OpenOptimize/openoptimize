// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest'
import { forgetAllWriting, keepWriting, keptText, keptWriting } from '../src/lib/kept-writing'

const body = (text: string) => ({ doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text }] }] }, seo_title: 'Title', description: '' })

afterEach(() => localStorage.clear())

it('keeps writing for one person, never offering it to another on the same browser', () => {
  keepWriting('sam', 'b1', { draft: body('Mine'), draftRevision: 3 })
  expect(keptWriting('sam', 'b1')?.draftRevision).toBe(3)
  expect(keptWriting('kim', 'b1')).toBeNull()
})

it('forgets everyone\'s kept writing on sign-out, and nothing else', () => {
  keepWriting('sam', 'b1', { draft: body('Mine') })
  localStorage.setItem('openoptimize:look', 'dark')
  forgetAllWriting()
  expect(keptWriting('sam', 'b1')).toBeNull()
  expect(localStorage.getItem('openoptimize:look')).toBe('dark')
})

it('gives the kept writing as plain text to copy', () => {
  expect(keptText({ draft: body('Some words.'), writer: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Brief note' }] }] }, at: 0 })).toBe('Title\n\nSome words.\n\nBrief note')
})

it('copies the slug with the rest when the writing cannot be put back', () => {
  expect(keptText({ draft: { ...body('Some words.'), slug: 'a-slug' }, at: 0 })).toBe('Title\n\n/a-slug\n\nSome words.')
})

it('copies the excerpt and alt text too', () => {
  const properties = { excerpt: 'An excerpt.', featured: { mode: 'first' as const, alt: 'An alt' }, social: { title: 'A social title.', description: 'A social description.', image: { mode: 'featured' as const } } }
  expect(keptText({ draft: { ...body('Some words.'), properties }, at: 0 })).toBe('Title\n\nAn excerpt.\n\nAn alt\n\nA social title.\n\nA social description.\n\nSome words.')
})
