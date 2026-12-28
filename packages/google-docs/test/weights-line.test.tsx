// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server'
import { blocksFromDoc, score, type Brief } from '@openoptimize/scorer'
import { describe, expect, it } from 'vitest'
import { ScoreEvidence } from '../src/Evidence'
import { brief as fixtureBrief } from '../../scorer/test/fixture'

// The score's Explain panel gives a non-default split as plain numbers, never as a "Custom weights" label (#274).
describe('ScoreEvidence weights line', () => {
  const draft = blocksFromDoc({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Sourdough starter flour.' }] }] })

  it('writes a non-default split out as numbers, with no label', () => {
    const brief = { ...fixtureBrief, weights: { coverage: 0.7, usage: 0.1, structure: 0.2 } }
    const html = renderToStaticMarkup(<ScoreEvidence brief={brief} result={score(brief, draft)} target={70} />)
    expect(html).toContain('This brief weights coverage 70, usage 10, structure 20.')
    expect(html).not.toMatch(/custom/i)
  })

  it('says nothing about the default split', () => {
    const brief = { ...fixtureBrief, weights: { coverage: 0.65, usage: 0.1, structure: 0.25 } }
    const html = renderToStaticMarkup(<ScoreEvidence brief={brief} result={score(brief, draft)} target={70} />)
    expect(html).not.toContain('This brief weights')
    expect(html).not.toMatch(/custom/i)
    expect(html).not.toMatch(/Set for this brief|do not compare/)
  })

  it('marks a range someone set, with what the ranking pages gave', () => {
    const brief: Brief = {
      ...fixtureBrief,
      words: { ...fixtureBrief.words, goal: 900 },
      checks: [{ id: 'paragraphs', kind: 'paragraph_range', min: 1, max: 3, original: { min: 18, max: 41 } }, { id: 'images', kind: 'image_range', min: 1, max: 2, original: null }],
    }
    const html = renderToStaticMarkup(<ScoreEvidence brief={brief} result={score(brief, draft)} target={70} />)
    expect(html).toContain('Set for this brief. Ranking pages: 18 to 41')
    expect(html).toContain('Set for this brief. The ranking pages gave no range')
    expect(html).toContain('Word goal set for this brief: 900.')
    expect(html).toContain('they do not compare')
  })
})
