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

describe('MetaFields slug', () => {
  const draw = (props: { slug?: string; editable?: boolean; keyword?: string }) => {
    localStorage.setItem('openoptimize.seo-fields', 'open')
    const host = document.createElement('div')
    document.body.append(host)
    const calls: string[] = []
    return {
      host,
      calls,
      render: async () => {
        vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
        const root = createRoot(host)
        await act(async () => root.render(<MetaFields brief={brief([])} meta={meta} editable={props.editable ?? true} onChange={() => {}} slug={props.slug ?? ''} keyword={props.keyword ?? 'Best Gutter Guards'} onSlug={(s) => calls.push(s)} />))
        return root
      },
    }
  }

  it('shows the keyword as the placeholder and fills it in with a button', async () => {
    const { host, calls, render } = draw({})
    const root = await render()
    const input = host.querySelector('input[id$="-slug"]') as HTMLInputElement
    expect(input.placeholder).toBe('best-gutter-guards')
    expect(host.querySelector('label[for$="-slug"]')?.textContent).toBe('Slug')
    const button = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Use the keyword')!
    await act(async () => button.click())
    expect(calls).toEqual(['best-gutter-guards'])
    await act(async () => root.unmount())
  })

  it('has no button once the slug is the keyword’s, and none when it cannot be edited', async () => {
    for (const props of [{ slug: 'best-gutter-guards' }, { editable: false }]) {
      const { host, render } = draw(props)
      const root = await render()
      expect([...host.querySelectorAll('button')].some((b) => b.textContent === 'Use the keyword')).toBe(false)
      if (props.editable === false) expect((host.querySelector('input[id$="-slug"]') as HTMLInputElement).disabled).toBe(true)
      await act(async () => root.unmount())
    }
  })

  it('takes what is typed as it is, and puts no range or score on it', async () => {
    const { host, calls, render } = draw({})
    const root = await render()
    const input = host.querySelector('input[id$="-slug"]') as HTMLInputElement
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    await act(async () => {
      set.call(input, 'Best Guards ')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(calls).toEqual(['Best Guards '])
    const field = input.closest('div.grid')!
    expect(field.querySelector('.tag')).toBeNull()
    await act(async () => root.unmount())
  })

  it('adds /slug to the folded line, and nothing when there is none', async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    localStorage.setItem('openoptimize.seo-fields', 'closed')
    for (const [slug, shown] of [['best-gutter-guards', true], ['', false]] as const) {
      const host = document.createElement('div')
      document.body.append(host)
      const root = createRoot(host)
      await act(async () => root.render(<MetaFields brief={brief([])} meta={meta} editable onChange={() => {}} slug={slug} keyword="x" onSlug={() => {}} />))
      expect(host.textContent?.includes('/best-gutter-guards')).toBe(shown)
      await act(async () => root.unmount())
    }
  })

  it('names a slug that cannot be saved, and makes a typed one into a slug on blur', async () => {
    const bad = draw({ slug: '!!!' })
    let root = await bad.render()
    expect(bad.host.textContent).toContain('at least one letter or number')
    expect(bad.host.querySelector('input[id$="-slug"]')?.getAttribute('aria-invalid')).toBe('true')
    await act(async () => root.unmount())
    const typed = draw({ slug: 'Best Guards ' })
    root = await typed.render()
    const input = typed.host.querySelector('input[id$="-slug"]') as HTMLInputElement
    await act(async () => {
      input.focus()
      input.blur()
    })
    expect(typed.calls).toEqual(['best-guards'])
    expect(typed.host.textContent).not.toContain('at least one letter or number')
    await act(async () => root.unmount())
  })
})
