// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'
import { api } from '../src/lib/api'
import type { BriefPage } from '../src/lib/types'
import { Briefs } from '../src/screens/Briefs'

it('includes the row details in the brief link’s accessible name', async () => {
  const page: BriefPage = {
    items: [{
      id: 'sample',
      keyword: 'how to make sourdough starter',
      title: '',
      country: 'AU',
      language: 'en',
      device: 'desktop',
      status: 'ready',
      progress: '',
      error: '',
      target: 70,
      score: 8,
      words: 41,
      shared_with: null,
      created: new Date().toISOString(),
      updated: new Date(Date.now() - 3_600_000).toISOString(),
    }],
    total: 1,
    page: 1,
    page_size: 50,
    counts: { all: 1, building: 0, choosing: 0, ready: 1, failed: 0 },
    stats: { briefs: 1, at_target: 0, with_writer: 0, average_score: 8 },
  }
  const get = vi.spyOn(api, 'get').mockResolvedValue(page)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    await act(async () => root.render(<MemoryRouter><Briefs /></MemoryRouter>))

    const link = host.querySelector('a[href="/briefs/sample"]')
    expect(link?.getAttribute('aria-label')).toBe(
      'how to make sourdough starter, AU, Draft, Not shared, 41 words, score 8, updated 1 hour ago',
    )
  } finally {
    act(() => root.unmount())
    host.remove()
    get.mockRestore()
    vi.unstubAllGlobals()
  }
})
