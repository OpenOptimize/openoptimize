// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server'
import { blocksFromDoc, score } from '@openoptimize/scorer'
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
  })
})
