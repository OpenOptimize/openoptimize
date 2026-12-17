import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { readiness, type Block, type Brief, type Result } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { ReadinessEvidence, readinessTone } from '../src/components/Readiness'

const brief = { keyword: 'sourdough starter', terms: [], checks: [], competitors: [], questions: [] } as unknown as Brief
const result = { score: 55, coverage: 0.58, usage: 0.5, structure: 0.49, words: 100, terms: [], checks: [], actions: [], weights: { coverage: 0.65, usage: 0.1, structure: 0.25 } } as unknown as Result
const blocks: Block[] = [
  { type: 'p', text: 'A sourdough starter is flour and water left to ferment until wild yeast makes it rise.' },
  { type: 'h2', text: 'What do you need?' },
  { type: 'li', text: 'Flour' },
]
const ready = readiness(brief, blocks)

describe('AI search readiness dial', () => {
  it('sits beside the score in the panel, with its own number', () => {
    const html = renderToStaticMarkup(<BriefPanel brief={brief} result={result} readiness={ready} target={80} />)
    expect(ready.score).toBe(60)
    expect(html).toContain('AI search readiness')
    expect(html).toContain('aria-label="AI search readiness 60 of 100, 3 of 5 checks passed. Separate from the content score. Explain"')
    // The collapsed row says how many checks pass, not just the number.
    expect(html).toContain('3 of 5 checks passed')
    // The content score is shown as it was.
    expect(html).toContain('aria-label="Score 55 of 100"')
  })

  it('is left out where no readiness is given', () => {
    expect(renderToStaticMarkup(<BriefPanel brief={brief} result={result} target={80} />)).not.toContain('AI search readiness')
  })

  it('explains every check: what was found, the fix, and why', () => {
    const html = renderToStaticMarkup(<ReadinessEvidence readiness={ready} />)
    for (const c of ready.checks) {
      expect(html).toContain(c.name)
      expect(html).toContain(c.found.replace(/"/g, '&quot;'))
      if (!c.pass) expect(html).toContain(c.fix.replace(/"/g, '&quot;'))
    }
    expect(html).toContain('it never changes the content score')
  })

  it('is green, yellow or orange, never the brand colour', () => {
    expect([100, 80, 79, 50, 49, 0].map(readinessTone)).toEqual(['var(--good)', 'var(--good)', 'var(--warn)', 'var(--warn)', 'var(--over)', 'var(--over)'])
  })
})
