// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { CustomWeightsTag } from '../src/Evidence'

describe('CustomWeightsTag', () => {
  it('writes the split out beside the focusable tag, shown on focus and hover', () => {
    const host = document.createElement('div')
    host.innerHTML = renderToStaticMarkup(<CustomWeightsTag weights={{ coverage: 1, usage: 0, structure: 0 }} />)
    const tag = host.querySelector('[tabindex="0"]')!
    expect(tag.textContent).toBe('Custom weights')
    const detail = tag.nextElementSibling!
    expect(detail.textContent).toBe('Coverage 100%, usage 0%, structure 0%')
    expect(tag.className).toContain('peer')
    expect(detail.className).toContain('peer-focus:inline')
    expect(detail.className).toContain('peer-hover:inline')
  })

  it('shows nothing for the default split', () => {
    expect(renderToStaticMarkup(<CustomWeightsTag weights={{ coverage: 0.65, usage: 0.1, structure: 0.25 }} />)).toBe('')
  })
})
