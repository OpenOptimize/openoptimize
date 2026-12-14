import { describe, expect, it } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { outlineOf } from '../src/lib/outline'

const page = (rank: number, extra: Partial<Brief['competitors'][number]> = {}): Brief['competitors'][number] => ({
  rank, url: `https://site${rank}.example/a`, domain: `site${rank}.example`, title: `Page ${rank}`, words: 900, subheadings: 2, excluded: null, score: 60, ...extra,
})
const brief = (competitors: Brief['competitors'], questions: string[] = []) => ({ competitors, questions }) as Brief

describe('outlineOf', () => {
  it('lists the read pages with their headings and leaves out the rest', () => {
    const o = outlineOf(brief([
      page(1, { headings: [{ level: 2, text: 'Feeding' }, { level: 3, text: 'How often' }] }),
      page(2, { excluded: 'Not chosen' }),
      page(3, { headings: [] }),
    ]))
    expect(o.pages.map((p) => [p.rank, p.headings.length])).toEqual([[1, 2], [3, 0]])
    expect(o.kept).toBe(true)
  })

  it('finds question headings once each and skips ones the search already gave', () => {
    const o = outlineOf(brief([
      page(1, { headings: [{ level: 2, text: 'When is it ready?' }, { level: 2, text: 'What flour is best?' }] }),
      page(2, { headings: [{ level: 3, text: 'when is it  ready?' }, { level: 2, text: 'Tools' }] }),
    ], ['What flour is best?']))
    expect(o.searched).toEqual(['What flour is best?'])
    expect(o.asked).toEqual(['When is it ready?'])
  })

  it('says when a brief was built before headings were kept', () => {
    const o = outlineOf(brief([page(1), page(2)], ['Is it hard?']))
    expect(o.kept).toBe(false)
    expect(o.pages.every((p) => p.headings.length === 0)).toBe(true)
  })
})
