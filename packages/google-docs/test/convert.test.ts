import { describe, expect, it } from 'vitest'
import { blocksFromDoc, score } from '@openoptimize/scorer'
import { brief } from '../../scorer/test/fixture'
import { draftHasContent, snapshotToDoc } from '../src/convert'
import type { DocSnapshot } from '../src/types'

describe('snapshotToDoc', () => {
  it('converts headings, soft breaks, safe marks, nested lists, tables, hr and images', () => {
    const snap: DocSnapshot = {
      docId: 'doc-1',
      title: 'Sourdough guide',
      imageCount: 3,
      elements: [
        { kind: 'paragraph', heading: 1, runs: [{ text: 'How to make sourdough starter' }], images: 0 },
        {
          kind: 'paragraph',
          heading: 0,
          runs: [
            { text: 'Start a sourdough starter with ' },
            { text: 'flour', bold: true },
            { text: ' and\nwater. ' },
            { text: 'Unsafe', link: 'javascript:alert(1)' },
            { text: ' and ' },
            { text: 'Safe', italic: true, strike: true, link: 'https://example.com/guide' },
          ],
          images: 1,
        },
        { kind: 'paragraph', heading: 2, runs: [{ text: 'Feeding your sourdough starter' }], images: 0 },
        { kind: 'listItem', ordered: false, nesting: 0, runs: [{ text: 'Mix flour and water' }], images: 0 },
        { kind: 'listItem', ordered: true, nesting: 1, runs: [{ text: 'Feed daily' }], images: 1 },
        { kind: 'listItem', ordered: false, nesting: 0, runs: [{ text: 'Bake bread' }], images: 0 },
        {
          kind: 'table',
          rows: [
            { cells: [{ paragraphs: [[{ text: 'Day' }]] }, { paragraphs: [[{ text: 'Feed' }]] }] },
            { cells: [{ paragraphs: [[{ text: '1' }]] }, { paragraphs: [[{ text: 'Flour' }]], images: 1 }] },
          ],
        },
        { kind: 'hr' },
      ],
    }

    const forScore = snapshotToDoc(snap, { includeImages: true })
    const blocks = blocksFromDoc(forScore)

    expect(blocks.filter((b) => b.type === 'image')).toHaveLength(3)
    expect(blocks.find((b) => b.type === 'h1')?.text).toBe('How to make sourdough starter')
    expect(blocks.find((b) => b.type === 'h2')?.text).toBe('Feeding your sourdough starter')

    // Soft line breaks map to hardBreak so words either side do not merge.
    const intro = blocks.find((b) => b.type === 'p')
    expect(intro?.text).toContain('and\nwater.')

    // Unsafe links are stripped while safe links and formatting marks remain.
    const textNodes = forScore.content?.[1]?.content ?? []
    expect(textNodes.find((n) => n.text === 'Unsafe')?.marks).toBeUndefined()
    expect(textNodes.find((n) => n.text === 'Safe')?.marks).toEqual([
      { type: 'italic' },
      { type: 'strike' },
      { type: 'link', attrs: { href: 'https://example.com/guide' } },
    ])

    // List nesting and table headers are preserved.
    const bullet = forScore.content?.find((n) => n.type === 'bulletList')
    expect(bullet?.content?.[0]?.content?.some((n) => n.type === 'orderedList')).toBe(true)
    const table = forScore.content?.find((n) => n.type === 'table')
    expect(table?.content?.[0]?.content?.[0]?.type).toBe('tableHeader')
    expect(table?.content?.[1]?.content?.[0]?.type).toBe('tableCell')

    // Runs cleanly through the unmodified scorer.
    const scored = score(brief, blocks)
    expect(scored.score).toBeGreaterThan(0)
    expect(scored.images).toBe(3)
    expect(scored.subheadings).toBe(1)

    // Syncing omits unhosted Google Docs image nodes so the web editor never shows broken images.
    const forSync = snapshotToDoc(snap, { includeImages: false })
    expect(blocksFromDoc(forSync).filter((b) => b.type === 'image')).toHaveLength(0)
  })

  it('returns an empty paragraph when the document has no elements', () => {
    const doc = snapshotToDoc({ docId: 'empty', title: 'Empty', elements: [], imageCount: 0 })
    expect(doc).toEqual({ type: 'doc', content: [{ type: 'paragraph' }] })
  })
})

describe('draftHasContent', () => {
  const cell = (type: string) => ({ type, content: [{ type: 'paragraph' }] })

  it('treats a doc of empty paragraphs and headings as empty', () => {
    expect(draftHasContent({ type: 'doc', content: [{ type: 'paragraph' }, { type: 'heading', attrs: { level: 2 } }] })).toBe(false)
    expect(draftHasContent({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: '  ' }] }] })).toBe(false)
  })

  it('counts a table template with empty cells as content', () => {
    const table = { type: 'table', content: [{ type: 'tableRow', content: [cell('tableHeader'), cell('tableCell')] }] }
    expect(draftHasContent({ type: 'doc', content: [table] })).toBe(true)
  })

  it('counts a list of empty items as content', () => {
    const list = { type: 'bulletList', content: [{ type: 'listItem', content: [{ type: 'paragraph' }] }] }
    expect(draftHasContent({ type: 'doc', content: [list] })).toBe(true)
  })
})
