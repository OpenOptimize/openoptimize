import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief, Check } from '@openoptimize/scorer'
import { MetaFields } from '../src/components/MetaFields'

const meta = { title: '', description: '' }
const brief = (checks: Check[]) => ({ checks }) as unknown as Brief
const hover = (b: Brief) =>
  [...renderToStaticMarkup(<MetaFields brief={b} meta={meta} editable onChange={() => {}} />).matchAll(/class="tag[^"]*"[^>]*title="([^"]*)"/g)].map((m) => m[1])

describe('MetaFields', () => {
  it('says the range comes from the search results only when it does', () => {
    const [title, description] = hover(
      brief([
        { id: 'seo-title-length', kind: 'seo_title_length', min: 40, max: 58 },
        { id: 'description-length', kind: 'description_length', min: 120, max: 160, general: true },
      ]),
    )
    expect(title).toMatch(/search results/)
    expect(description).toMatch(/general guide/)
    expect(description).not.toMatch(/search results show|ranking pages/)
  })

  it('marks a brief that does not score the fields as a guide only', () => {
    expect(hover(brief([]))).toEqual([expect.stringMatching(/guide only/i), expect.stringMatching(/guide only/i)])
  })

  it('does not call the fields scored when structure carries no weight', () => {
    const checks: Check[] = [
      { id: 'seo-title-length', kind: 'seo_title_length', min: 40, max: 58 },
      { id: 'description-length', kind: 'description_length', min: 120, max: 160 },
    ]
    const zero = { checks, weights: { coverage: 1, usage: 0, structure: 0 } } as unknown as Brief
    const some = { checks, weights: { coverage: 0.65, usage: 0.1, structure: 0.25 } } as unknown as Brief
    for (const tip of hover(zero)) {
      expect(tip).toMatch(/no weight/)
      expect(tip).not.toMatch(/^Scored/)
    }
    for (const tip of hover(some)) expect(tip).toMatch(/^Scored/)
  })
})
