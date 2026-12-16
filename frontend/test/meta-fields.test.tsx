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
})
