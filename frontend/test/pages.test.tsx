import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { PagesPanel } from '../src/components/Pages'

const page = (rank: number, extra: Partial<Brief['competitors'][number]> = {}): Brief['competitors'][number] => ({
  rank, url: `https://site${rank}.example/a`, domain: `site${rank}.example`, title: `Page ${rank}`, words: 900, subheadings: 2, excluded: null, score: 60, ...extra,
})

describe('PagesPanel', () => {
  it('marks a page that was read thinly', () => {
    const brief = { keyword: 'computer repair cost', competitors: [page(1), page(2, { words: 318, thin: true })] } as Brief
    const html = renderToStaticMarkup(<PagesPanel brief={brief} error="" rebuild={async () => {}} />)
    expect(html.match(/Most of the page could not be read/g)).toHaveLength(1)
    // On its own line that wraps, so a narrow panel cannot cut it off.
    expect(html).toMatch(/318 words · scores 60<\/span><span class="block text-\[12.5px\] text-muted-foreground">Most of the page could not be read<\/span>/)
  })

  // The split is the workspace's choice; the score's Explain panel gives it as numbers (#274).
  it('never labels the page scores Custom weights', () => {
    const competitors = [page(1), page(2)]
    const custom = { keyword: 'gutters', competitors, weights: { coverage: 1, usage: 0, structure: 0 } } as Brief
    const standard = { keyword: 'gutters', competitors, weights: { coverage: 0.65, usage: 0.1, structure: 0.25 } } as Brief
    expect(renderToStaticMarkup(<PagesPanel brief={custom} error="" rebuild={async () => {}} />)).not.toContain('Custom weights')
    expect(renderToStaticMarkup(<PagesPanel brief={standard} error="" rebuild={async () => {}} />)).not.toContain('Custom weights')
  })
})
