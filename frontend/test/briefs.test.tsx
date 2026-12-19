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
      started: true,
      shared_with: null,
      folder: null,
      tags: [],
      created: new Date().toISOString(),
      updated: new Date(Date.now() - 3_600_000).toISOString(),
    }],
    total: 1,
    page: 1,
    page_size: 50,
    counts: { all: 1, building: 0, choosing: 0, ready: 1, failed: 0 },
    stats: { briefs: 1, at_target: 0, with_writer: 0, average_score: 8 },
  }
  const get = vi.spyOn(api, 'get').mockImplementation(async (path: string) => (path.startsWith('/briefs') ? page : []) as never)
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

it('says a saved draft with no score has its score unavailable, not that it has not started', async () => {
  const row = (id: string, words: number, started: boolean): BriefPage['items'][number] => ({
    id, keyword: `keyword ${id}`, title: '', country: 'AU', language: 'en', device: 'desktop', status: 'ready',
    progress: '', error: '', target: 70, score: null, words, started, shared_with: null, folder: null, tags: [],
    created: new Date().toISOString(), updated: new Date(Date.now() - 3_600_000).toISOString(),
  })
  const page: BriefPage = {
    items: [row('written', 8, true), row('meta-only', 0, true), row('empty', 0, false)],
    total: 3,
    page: 1,
    page_size: 50,
    counts: { all: 3, building: 0, choosing: 0, ready: 3, failed: 0 },
    stats: { briefs: 3, at_target: 0, with_writer: 0, average_score: null },
  }
  const get = vi.spyOn(api, 'get').mockImplementation(async (path: string) => (path.startsWith('/briefs') ? page : []) as never)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    await act(async () => root.render(<MemoryRouter><Briefs /></MemoryRouter>))
    const label = (id: string) => host.querySelector(`a[href="/briefs/${id}"]`)?.getAttribute('aria-label') ?? ''
    expect(label('written')).toContain('8 words, Score unavailable')
    // A saved SEO title and description, but no body yet: still started.
    expect(label('meta-only')).toContain('0 words, Score unavailable')
    expect(label('empty')).toContain('0 words, Not started')
  } finally {
    act(() => root.unmount())
    host.remove()
    get.mockRestore()
    vi.unstubAllGlobals()
  }
})

it('filters by folder and tag, shows them on the row and files a brief', async () => {
  const acme = { id: 'f1', name: 'Acme', briefs: 1 }
  const launch = { id: 't1', name: 'Launch', briefs: 1 }
  const evergreen = { id: 't2', name: 'Evergreen', briefs: 0 }
  const page: BriefPage = {
    items: [{
      id: 'filed', keyword: 'rye bread', title: '', country: 'AU', language: 'en', device: 'desktop', status: 'ready',
      progress: '', error: '', target: 70, score: 50, words: 10, started: true, shared_with: null,
      folder: { id: 'f1', name: 'Acme' }, tags: [{ id: 't1', name: 'Launch' }],
      created: new Date().toISOString(), updated: new Date().toISOString(),
    }],
    total: 1,
    page: 1,
    page_size: 50,
    counts: { all: 1, building: 0, choosing: 0, ready: 1, failed: 0 },
    stats: { briefs: 1, at_target: 0, with_writer: 0, average_score: 50 },
  }
  const asked: string[] = []
  const get = vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    asked.push(path)
    if (path === '/folders') return [acme] as never
    if (path === '/tags') return [evergreen, launch] as never
    return page as never
  })
  const patch = vi.spyOn(api, 'patch').mockResolvedValue({} as never)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={['/briefs?folder=f1&tag=t1&q=rye']}><Briefs /></MemoryRouter>))

    // The filters go to the server with the search, and show what is picked.
    const listed = new URLSearchParams(asked.find((p) => p.startsWith('/briefs?'))!.split('?')[1])
    expect([listed.get('folder'), listed.get('tag'), listed.get('q')]).toEqual(['f1', 't1', 'rye'])
    expect((host.querySelector('select[aria-label="Folder"]') as HTMLSelectElement).value).toBe('f1')
    expect((host.querySelector('select[aria-label="Tag"]') as HTMLSelectElement).value).toBe('t1')

    const link = host.querySelector('a[href="/briefs/filed"]')
    expect(link?.getAttribute('aria-label')).toContain('rye bread, AU, in Acme, tagged Launch, Draft')
    expect(link?.textContent).toContain('Acme')

    // Filing: take it out of the folder, add a tag, save.
    await act(async () => (host.querySelector('button[aria-label="Folder and tags for rye bread"]') as HTMLButtonElement).click())
    const dialog = document.body.querySelector('[role="dialog"]')!
    const folder = dialog.querySelector('select') as HTMLSelectElement
    await act(async () => {
      folder.value = ''
      folder.dispatchEvent(new Event('change', { bubbles: true }))
    })
    const tagButton = [...dialog.querySelectorAll('button[aria-pressed]')].find((b) => b.textContent === 'Evergreen') as HTMLButtonElement
    await act(async () => tagButton.click())
    expect(tagButton.getAttribute('aria-pressed')).toBe('true')
    const save = [...dialog.querySelectorAll('button')].find((b) => b.textContent === 'Save') as HTMLButtonElement
    await act(async () => save.click())
    expect(patch).toHaveBeenCalledWith('/briefs/filed', { folder: null, tags: ['t1', 't2'] })
  } finally {
    act(() => root.unmount())
    host.remove()
    get.mockRestore()
    patch.mockRestore()
    vi.unstubAllGlobals()
  }
})
