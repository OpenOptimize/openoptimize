// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { forgetAllWriting, forgetOwn, keepWriting, keptText, keptWriting, linkKeeper } from '../src/lib/kept-writing'

const body = (text: string) => ({ doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text }] }] }, seo_title: 'Title', description: '' })

afterEach(() => localStorage.clear())

it('keeps writing for one person, never offering it to another on the same browser', () => {
  keepWriting({ userId: 'sam', briefId: 'b1', opening: 'one' }, { draft: body('Mine'), draftRevision: 3 })
  expect(keptWriting('sam', 'b1')?.draftRevision).toBe(3)
  expect(keptWriting('kim', 'b1')).toBeNull()
})

it('forgets everyone\'s kept writing on sign-out, and nothing else', () => {
  keepWriting({ userId: 'sam', briefId: 'b1', opening: 'one' }, { draft: body('Mine') })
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

it('keeps one copy each time a brief is opened, offers the newest, and forgets only its own', () => {
  const first = { userId: 'sam', briefId: 'b1', opening: 'one' }
  const second = { ...first, opening: 'two' }
  vi.useFakeTimers({ now: 1_000_000_000_000 })
  keepWriting(first, { draft: body('First') })
  vi.setSystemTime(1_000_000_001_000)
  keepWriting(second, { draft: body('Second') })
  expect(keptWriting('sam', 'b1')?.draft).toEqual(body('Second'))
  forgetOwn(second)
  expect(keptWriting('sam', 'b1')?.draft).toEqual(body('First'))
  vi.setSystemTime(1_000_000_000_000 + 8 * 86_400_000)
  expect(keptWriting('sam', 'b1')).toBeNull()
  expect(localStorage.length).toBe(0)
  vi.useRealTimers()
})

it('offers a copy kept before each opening had its own', () => {
  localStorage.setItem('openoptimize:unsaved:sam:b1', JSON.stringify({ draft: body('Older'), at: Date.now() }))
  expect(keptWriting('sam', 'b1')?.draft).toEqual(body('Older'))
})

it('says when the browser has no room', () => {
  const full = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full') })
  expect(keepWriting({ userId: 'sam', briefId: 'b1', opening: 'one' }, { draft: body('Mine') })).toBe(false)
  full.mockRestore()
})

it('never keeps a whole share link', () => {
  expect(linkKeeper('abcdefghijklmnopqrstuvwxyz').briefId).toBe('abcdefghijkl')
})
