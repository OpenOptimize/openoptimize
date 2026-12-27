import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { PagesPanel, pagesRead } from '../src/components/Pages'
import * as session from '../src/lib/session'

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

  describe('rebuilding from the same pages', () => {
    afterEach(() => { vi.restoreAllMocks() })
    const built = (builder: string) => ({ keyword: 'gutters', builder, competitors: [page(1), page(2), page(3), page(4, { excluded: 'A video' })] }) as Brief
    const html = (brief: Brief, server: string) => {
      vi.spyOn(session, 'useSignedIn').mockReturnValue({ meta: { builder: server } } as ReturnType<typeof session.useSignedIn>)
      return renderToStaticMarkup(<PagesPanel brief={brief} error="" rebuild={async () => {}} />)
    }

    it('can start with no tick changed, and reads only the pages the brief reads now', () => {
      const same = html(built('0.18.0'), '0.18.0')
      expect(same).toMatch(/<button[^>]*>Rebuild brief/)
      expect(same).not.toMatch(/<button[^>]*disabled=""[^>]*>Rebuild brief/)
      expect(same).toContain('Same pages. No new search.')
      expect(pagesRead(built('0.18.0'))).toEqual([1, 2, 3].map((n) => `https://site${n}.example/a`))
    })

    it('says when an older version built the brief, and only then', () => {
      expect(html(built('0.9.0'), '0.18.0')).toContain('An older version of OpenOptimize built this brief')
      expect(html(built('0.18.0'), '0.18.0')).not.toContain('An older version')
      expect(html(built('0.18.0'), 'test')).not.toContain('An older version')
    })
  })
})
