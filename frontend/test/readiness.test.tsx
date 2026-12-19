import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { readiness, type Block, type Brief, type Result } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { adviceSummary, ReadinessEvidence } from '../src/components/Readiness'

const brief = { keyword: 'sourdough starter', terms: [], checks: [], competitors: [], questions: [] } as unknown as Brief
const result = { score: 55, coverage: 0.58, usage: 0.5, structure: 0.49, words: 100, terms: [], checks: [], actions: [], weights: { coverage: 0.65, usage: 0.1, structure: 0.25 } } as unknown as Result
const blocks: Block[] = [
  { type: 'p', text: 'A sourdough starter is flour and water left to ferment until wild yeast makes it rise.' },
  { type: 'h2', text: 'What do you need?' },
  { type: 'li', text: 'Flour' },
]
const ready = readiness(brief, blocks)

describe('AI search advice', () => {
  it('sits under the score in the panel, with no number of its own', () => {
    const html = renderToStaticMarkup(<BriefPanel brief={brief} result={result} readiness={ready} target={80} />)
    expect(html).toContain('AI search advice')
    expect(html).toContain('aria-label="AI search advice: 2 suggestions. Advice only, separate from the content score. Explain"')
    expect(html).toContain('2 suggestions')
    expect(html).not.toMatch(/of 100,|checks passed/)
    // The content score is shown as it was.
    expect(html).toContain('aria-label="Score 55 of 100"')
  })

  it('is left out where no advice is given', () => {
    expect(renderToStaticMarkup(<BriefPanel brief={brief} result={result} target={80} />)).not.toContain('AI search advice')
  })

  it('says how many suggestions are open, or that there is nothing to change', () => {
    expect(adviceSummary(ready)).toBe('2 suggestions')
    const one = { ...ready, checks: ready.checks.map((c, i) => ({ ...c, pass: i !== 0 })) }
    expect(adviceSummary(one)).toBe('1 suggestion')
    expect(adviceSummary({ ...ready, checks: ready.checks.map((c) => ({ ...c, pass: true })) })).toBe('Nothing to change')
  })

  it('explains every check: what was found, the fix, and why', () => {
    const html = renderToStaticMarkup(<ReadinessEvidence readiness={ready} />)
    for (const c of ready.checks) {
      expect(html).toContain(c.name)
      expect(html).toContain(c.found.replace(/"/g, '&quot;'))
      if (!c.pass) expect(html).toContain(c.fix.replace(/"/g, '&quot;'))
    }
    expect(html).toContain('never changes the content score')
    expect(html).not.toContain('of 100')
  })
})
