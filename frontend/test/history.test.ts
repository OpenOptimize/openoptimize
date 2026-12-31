import { describe, expect, it } from 'vitest'
import { byDay, changedParts, dayOf, differences, labelText, personOf, sameText, scoreText, type Held } from '../src/lib/history'
import { NO_PROPERTIES } from '../src/lib/properties'
import type { VersionRow } from '../src/lib/types'

const NOW = new Date(2026, 11, 28, 15, 0)
const at = (h: number, m: number, day = 28) => new Date(2026, 11, day, h, m).toISOString()
const version = (id: string, when: string, more: Partial<VersionRow> = {}): VersionRow => ({ id, at: when, labels: [], by: 'Sam', link: false, via: 'app', words: 10, score: 50, ...more })
const named = (name: string) => ({ what: 'named' as const, name, by: 'Priya', link: false, at: at(1, 0) })

describe('the list', () => {
  it('goes by day', () => {
    expect(dayOf(at(0, 0), NOW)).toBe('Today')
    expect(dayOf(at(23, 59, 27), NOW)).toBe('Yesterday')
    expect(dayOf(at(9, 0, 20), NOW)).toBe('Sun, 20 Dec')
    expect(dayOf(new Date(2025, 4, 2).toISOString(), NOW)).toBe('2 May 2025')
  })

  it('folds automatic versions made close together by one person', () => {
    const days = byDay([
      version('a', at(14, 20)), version('b', at(14, 15)), version('c', at(14, 10)), version('d', at(14, 9)),
      version('e', at(14, 8), { by: 'Priya' }), version('f', at(14, 7), { by: 'Priya', labels: [named('Ready')] }), version('g', at(14, 6), { by: 'Priya' }),
    ], NOW)
    expect(days.map((d) => d.day)).toEqual(['Today'])
    expect(days[0]?.rows.map((r) => [r.version.id, r.folded.map((v) => v.id)])).toEqual([['a', ['b', 'c']], ['d', []], ['e', []], ['f', []], ['g', []]])
  })

  it('never folds across midnight', () => {
    expect(byDay([version('a', at(0, 1)), version('b', at(23, 58, 27))], NOW).map((d) => d.rows.length)).toEqual([1, 1])
  })

  it('says who, and how when it was not the editor', () => {
    expect(personOf(version('a', at(1, 0)))).toBe('Sam')
    expect(personOf(version('a', at(1, 0), { via: 'docs', link: true }))).toBe('Sam, through Google Docs')
    expect(personOf(version('a', at(1, 0), { by: '', via: 'link', link: true }))).toBe('Someone with a share link')
    expect(personOf(version('a', at(1, 0), { by: '', via: '' }))).toBe('')
    expect(labelText(named('Ready for Jo'))).toBe('Ready for Jo')
  })
})

describe('what a restore changes', () => {
  const held: Held = { doc: { type: 'doc' }, words: 590, title: 'Title', description: '', slug: 'old', props: NO_PROPERTIES, ticked: ['a'], missing: [] }

  it('lists only what differs', () => {
    const now = { ...held, doc: { type: 'doc', content: [] }, words: 1612, props: { ...NO_PROPERTIES, alt: 'x' } }
    const { differ, same } = differences(held, now, 'no')
    expect(differ.map((d) => d.part)).toEqual(['text', 'featured'])
    expect(differ[0]?.detail).toBe('590 words, now 1,612')
    expect(sameText(same)).toBe('SEO title, meta description, excerpt, social sharing, marked facts and slug are the same in both.')
  })

  it('leaves the slug out once the draft is in WordPress, or may be', () => {
    const now = { ...held, slug: 'new' }
    expect(differences(held, now, 'no').differ).toEqual([{ part: 'slug', label: 'Slug', detail: '/old', on: true }])
    for (const [there, why] of [['yes', 'is in WordPress'], ['unknown', 'couldn’t check']] as const) {
      const [slug] = differences(held, now, there).differ
      expect(slug?.on).toBe(false)
      expect(slug?.detail).toMatch(/^\/old\. Left out/)
      expect(slug?.detail).toContain(why)
    }
  })

  it('compares facts and image ids however they are written', () => {
    const chosen = { ...NO_PROPERTIES, mode: 'chosen' as const, image: 'AB' }
    const now = { ...held, props: { ...chosen, image: 'ab' }, ticked: ['b', 'a'] }
    expect(differences({ ...held, props: chosen, ticked: ['a', 'b'] }, now, 'no').differ).toEqual([])
  })
})

it('says how the score differs, and why', () => {
  expect(scoreText(74, 74, false)).toBe('Score 74.')
  expect(scoreText(59, 62, false)).toBe('Scored 59 at the time. With today’s scoring rules it is 62.')
  expect(scoreText(59, 62, true)).toBe('Scored 59 at the time. The brief has changed since, and it is now 62.')
  expect(scoreText(null, 62, false)).toBe('Score 62 today. It was not scored at the time.')
  expect(scoreText(59, null, false)).toBe('Scored 59 at the time.')
})

describe('the parts beside the text', () => {
  const held: Held = { doc: { type: 'doc' }, words: 9, title: 'Old', description: '', slug: '', props: NO_PROPERTIES, ticked: [], missing: [] }
  it('lists only what differs', () => {
    expect(changedParts(held, held)).toEqual([])
    expect(changedParts(held, { ...held, title: 'New', slug: 'clean-gutters' })).toEqual([{ label: 'SEO title', was: 'Old', is: 'New' }, { label: 'Slug', was: '', is: '/clean-gutters' }])
  })
})
