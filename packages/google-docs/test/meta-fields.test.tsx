import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief, Check } from '@openoptimize/scorer'
import { MetaPanel } from '../src/MetaFields'

const checks: Check[] = [
  { id: 'seo-title-length', kind: 'seo_title_length', min: 40, max: 58 },
  { id: 'description-length', kind: 'description_length', min: 120, max: 160 },
]
const hover = (structure: number) => {
  const brief = { checks, weights: { coverage: 1 - structure, usage: 0, structure } } as unknown as Brief
  const html = renderToStaticMarkup(<MetaPanel brief={brief} meta={{ title: '', description: '' }} editable onChange={() => {}} />)
  return [...html.matchAll(/class="oo-tag[^"]*"[^>]*title="([^"]*)"/g)].map((m) => m[1])
}

describe('MetaPanel', () => {
  it('does not call the fields scored when structure carries no weight', () => {
    const zero = hover(0)
    expect(zero).toHaveLength(2)
    for (const tip of zero) {
      expect(tip).toMatch(/no weight/)
      expect(tip).not.toMatch(/^Scored/)
    }
    for (const tip of hover(0.25)) expect(tip).toMatch(/^Scored/)
  })
})
