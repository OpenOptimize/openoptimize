// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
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

describe('MetaFields folded away', () => {
  it('shows one line with each length and remembers the choice', async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    localStorage.removeItem('openoptimize.seo-fields')
    const b = brief([{ id: 'seo-title-length', kind: 'seo_title_length', min: 30, max: 60 }])
    const host = document.createElement('div')
    document.body.appendChild(host)
    const root = createRoot(host)
    try {
      await act(async () => root.render(<MetaFields brief={b} meta={{ title: 'Clean gutters', description: 'Short' }} editable onChange={() => {}} />))
      expect(host.querySelector('input')).not.toBeNull()
      await act(async () => (host.querySelector('[aria-label="Hide SEO title and meta description"]') as HTMLButtonElement).click())
      expect(localStorage.getItem('openoptimize.seo-fields')).toBe('closed')
      expect(host.querySelector('input, textarea')).toBeNull()
      const line = host.querySelector('button[aria-expanded="false"]')!
      expect(line.textContent).toContain('SEO title13 of 30 to 60 characters')
      expect(line.textContent).toContain('Meta description5 of')
      expect(document.activeElement).toBe(line)
      expect(line.getAttribute('aria-label')).toBe('Show SEO title and meta description')
      expect(document.getElementById(line.getAttribute('aria-describedby')!)?.textContent).toContain('Meta description5 of')
      await act(async () => (line as HTMLButtonElement).click())
      expect(localStorage.getItem('openoptimize.seo-fields')).toBe('open')
      expect(host.querySelector('input')).not.toBeNull()
    } finally {
      act(() => root.unmount())
      host.remove()
      vi.unstubAllGlobals()
      localStorage.removeItem('openoptimize.seo-fields')
    }
  })
})
