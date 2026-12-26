// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { score, type Brief, type Weights } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { ScoreEvidence } from '../src/components/Evidence'
import { api } from '../src/lib/api'
import * as session from '../src/lib/session'
import type { BriefFull, BriefPage, WorkspaceSettings } from '../src/lib/types'
import { Briefs } from '../src/screens/Briefs'
import { HowScoresWork } from '../src/screens/HowScoresWork'

function makeBrief(weights: Weights): Brief {
  return {
    schema: 1,
    builder: '0.7.1',
    keyword: 'how to clean gutters',
    keywordTokens: ['clean', 'gutter'],
    locale: { country: 'AU', language: 'en', device: 'desktop' },
    fetchedAt: '2026-12-17T00:00:00Z',
    weights,
    terms: [
      {
        id: 'gutters',
        term: 'gutters',
        variants: ['gutters', 'gutter'],
        tier: 'essential',
        weight: 2.5,
        min: 2,
        max: 6,
        uses: [3, 4, 5],
        usedBy: 3,
        inHeadings: 2,
        signals: { prevalence: 1, headings: 0.67, specificity: 0.8, relevance: 0.5 },
      },
    ],
    checks: [
      { id: 'title', kind: 'keyword_in_title', weight: 5 },
      { id: 'intro', kind: 'keyword_in_intro', weight: 5 },
    ],
    words: { min: 400, max: 900, median: 600 },
    competitors: [
      { rank: 1, url: 'https://a.example', domain: 'a.example', title: 'Clean gutters', words: 600, subheadings: 3, excluded: null, score: 80 },
    ],
    questions: [],
  }
}

async function mount(node: React.ReactNode) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(node))
  return { host, done: () => { act(() => root.unmount()); host.remove() } }
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

// A workspace's split is its own choice (decision 0038, amended for #274): the Explain panel gives a
// non-default split as plain numbers, and nothing anywhere labels it "Custom weights".
it('gives a non-default split in the Explain panel as a plain line of numbers, with no label', async () => {
  const custom = makeBrief({ coverage: 0.85, usage: 0.15, structure: 0 })
  const customResult = score(custom, [{ type: 'p', text: 'Clean gutters carefully.' }])
  const { host, done } = await mount(<BriefPanel brief={custom} result={customResult} target={80} />)
  try {
    expect(host.textContent).not.toContain('Custom weights')
  } finally {
    done()
  }

  const evidence = await mount(<MemoryRouter><ScoreEvidence brief={custom} result={customResult} target={80} /></MemoryRouter>)
  try {
    expect(evidence.host.textContent).toContain('This brief weights coverage 85, usage 15, structure 0.')
    expect(evidence.host.textContent).not.toMatch(/custom/i)
    // A shared link's writer has no account, so How scores work is not offered.
    expect(evidence.host.querySelector('a[href="/how-scores-work"]')).toBeNull()
  } finally {
    evidence.done()
  }

  const normal = makeBrief({ coverage: 0.65, usage: 0.1, structure: 0.25 })
  const normalResult = score(normal, [{ type: 'p', text: 'Clean gutters carefully.' }])
  const plain = await mount(<BriefPanel brief={normal} result={normalResult} target={80} />)
  try {
    expect(plain.host.textContent).not.toContain('Custom weights')
  } finally {
    plain.done()
  }
  const plainEvidence = await mount(<MemoryRouter><ScoreEvidence brief={normal} result={normalResult} target={80} /></MemoryRouter>)
  try {
    expect(plainEvidence.host.textContent).not.toContain('This brief weights')
  } finally {
    plainEvidence.done()
  }
})

it('links the Explain panel to How scores work for someone signed in', async () => {
  vi.spyOn(session, 'useSignedIn').mockReturnValue({
    user: { id: 'u1', email: 'sam@example.com', name: 'Sam' },
    workspace: { id: 'w1', name: 'My workspace', role: 'member' },
  } as never)
  const brief = makeBrief({ coverage: 0.65, usage: 0.1, structure: 0.25 })
  const { host, done } = await mount(<MemoryRouter><ScoreEvidence brief={brief} result={score(brief, [{ type: 'p', text: 'Gutters.' }])} target={80} /></MemoryRouter>)
  try {
    expect(host.querySelector('a[href="/how-scores-work"]')?.textContent).toBe('How scores work')
  } finally {
    done()
  }
})

it('says which split the workspace uses on How scores work, read-only, with a Change link', async () => {
  const customWeights = { coverage: 0.85, usage: 0.15, structure: 0 }
  const settings: WorkspaceSettings = {
    can_manage: true,
    score_split: { coverage: 85, usage: 15, structure: 0 },
    default_score_split: { coverage: 65, usage: 10, structure: 25 },
    ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
    default_ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
  }
  const page: BriefPage = {
    items: [{
      id: 'b1',
      keyword: 'how to clean gutters',
      title: '',
      country: 'AU',
      language: 'en',
      device: 'desktop',
      status: 'ready',
      progress: '',
      error: '',
      target: 80,
      score: 72,
      weights: customWeights,
      words: 120,
      started: true,
      shared_with: null,
      folder: null,
      tags: [],
      created: '2026-12-17T00:00:00Z',
      updated: '2026-12-17T00:00:00Z',
    }],
    total: 1,
    page: 1,
    page_size: 200,
    counts: { all: 1, building: 0, choosing: 0, ready: 1, failed: 0, done: 0 },
    stats: { briefs: 1, at_target: 0, with_writer: 0, average_score: 72 },
  }
  const full: BriefFull = {
    ...page.items[0]!,
    data: makeBrief(customWeights),
    draft: {
      doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Clean gutters safely.' }] }] },
      seo_title: '',
      description: '',
      revision: 1,
      score: 72,
      words: 4,
      scorer: '0.4.0',
      updated: '2026-12-17T00:00:00Z',
    },
    also: [],
    found: [],
    pages: [],
    terms_added: [],
    max_upload_bytes: 5_000_000,
    writer_brief: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 },
  }

  vi.spyOn(session, 'useSession').mockReturnValue({
    user: { id: 'u1', email: 'sam@example.com', name: 'Sam' },
    workspace: { id: 'w1', name: 'My workspace' },
    meta: { builder: '0.7.1', scorer: '0.4.0', markets: [], search_ready: false, fallback_fetch_ready: false, language_ready: false },
    signOut: async () => {},
    setUser: () => {},
  })
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/settings') return settings as never
    if (path.startsWith('/briefs?')) return page as never
    if (path === '/briefs/b1') return full as never
    throw new Error(`Unexpected GET ${path}`)
  })

  const { host, done } = await mount(<MemoryRouter><HowScoresWork /></MemoryRouter>)
  try {
    // Allow follow-up fetch for the selected example brief to settle.
    await act(async () => { await Promise.resolve() })
    const text = host.textContent ?? ''
    expect(text).toContain('This workspace uses its own split: 85, 15 and 0.')
    expect(text).not.toMatch(/custom/i)
    expect(text).toContain('85%')
    expect(text).toContain('15%')
    expect(text).toContain('0%')
    expect(host.querySelector('a[href="/settings/scoring"]')?.textContent).toBe('Change')
    // For reading only: nothing here changes a weight.
    expect(host.querySelector('input[type="number"], button[aria-label="More"], button[aria-label="Less"], button[aria-label^="Increase"], button[aria-label^="Decrease"]')).toBeNull()
  } finally {
    done()
  }
})

it('keeps the briefs list free of the Custom weights badge', async () => {
  const page: BriefPage = {
    items: [
      {
        id: 'custom',
        keyword: 'custom keyword',
        title: '',
        country: 'AU',
        language: 'en',
        device: 'desktop',
        status: 'ready',
        progress: '',
        error: '',
        target: 80,
        score: 74,
        weights: { coverage: 1, usage: 0, structure: 0 },
        words: 300,
        started: true,
        shared_with: null,
        folder: null,
        tags: [],
        created: '2026-12-17T00:00:00Z',
        updated: '2026-12-17T00:00:00Z',
      },
      {
        id: 'standard',
        keyword: 'default keyword',
        title: '',
        country: 'AU',
        language: 'en',
        device: 'desktop',
        status: 'ready',
        progress: '',
        error: '',
        target: 80,
        score: 68,
        weights: { coverage: 0.65, usage: 0.1, structure: 0.25 },
        words: 300,
        started: true,
        shared_with: null,
        folder: null,
        tags: [],
        created: '2026-12-17T00:00:00Z',
        updated: '2026-12-17T00:00:00Z',
      },
    ],
    total: 2,
    page: 1,
    page_size: 50,
    counts: { all: 2, building: 0, choosing: 0, ready: 2, failed: 0, done: 0 },
    stats: { briefs: 2, at_target: 0, with_writer: 0, average_score: 71 },
  }
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => (path.startsWith('/briefs') ? page : []) as never)
  const { host, done } = await mount(<MemoryRouter><Briefs /></MemoryRouter>)
  try {
    // The split is shown on How scores work and in the score's Explain panel, as numbers.
    expect(host.textContent).not.toContain('Custom weights')
    expect(host.querySelector('a[href="/briefs/custom"]')?.getAttribute('aria-label')).not.toContain('custom weights')
    expect(host.querySelector('a[href="/briefs/custom"]')?.getAttribute('aria-label')).toContain('score 74')
  } finally {
    done()
  }
})

function mountScoring(settings: () => Promise<WorkspaceSettings>, example?: () => Promise<BriefFull>) {
  const weights = { coverage: 0.65, usage: 0.1, structure: 0.25 }
  const item = {
    id: 'b1', keyword: 'how to clean gutters', title: '', country: 'AU', language: 'en', device: 'desktop', status: 'ready',
    progress: '', error: '', target: 80, score: 72, weights, words: 4, started: true, shared_with: null, folder: null, tags: [],
    created: '2026-12-17T00:00:00Z', updated: '2026-12-17T00:00:00Z',
  } as BriefPage['items'][number]
  const page = { items: [item], total: 1, page: 1, page_size: 200, counts: { all: 1, building: 0, choosing: 0, ready: 1, failed: 0, done: 0 }, stats: { briefs: 1, at_target: 0, with_writer: 0, average_score: 72 } } as BriefPage
  const full = {
    ...item,
    data: makeBrief(weights),
    draft: { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Clean gutters safely.' }] }] }, seo_title: '', description: '', revision: 1, score: 72, words: 4, scorer: '0.4.0', updated: '2026-12-17T00:00:00Z' },
  } as BriefFull
  vi.spyOn(session, 'useSession').mockReturnValue({
    user: { id: 'u1', email: 'sam@example.com', name: 'Sam' },
    workspace: { id: 'w1', name: 'My workspace' },
    meta: { builder: '0.7.1', scorer: '0.4.0', markets: [], search_ready: false, fallback_fetch_ready: false, language_ready: false },
    signOut: async () => {},
    setUser: () => {},
  })
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/settings') return (await settings()) as never
    if (path.startsWith('/briefs?')) return page as never
    if (path === '/briefs/b1') return (example ? await example() : full) as never
    throw new Error(`Unexpected GET ${path}`)
  })
  return mount(<MemoryRouter><HowScoresWork /></MemoryRouter>)
}

const defaults: WorkspaceSettings = {
  can_manage: true,
  score_split: { coverage: 65, usage: 10, structure: 25 },
  default_score_split: { coverage: 65, usage: 10, structure: 25 },
  ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
  default_ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
}

it('offers no Change link to someone who cannot change the split', async () => {
  vi.spyOn(session, 'useCan').mockReturnValue((action) => action !== 'manage' && action !== 'own')
  const { host, done } = await mountScoring(async () => defaults)
  try {
    await act(async () => { await Promise.resolve() })
    expect(host.textContent).toContain('This workspace uses the default split: 65, 10 and 25.')
    expect(host.querySelector('a[href="/settings/scoring"]')).toBeNull()
  } finally {
    done()
  }
})

it('says the workspace split could not be loaded instead of claiming the default', async () => {
  const { host, done } = await mountScoring(async () => { throw new Error('offline') })
  try {
    await act(async () => { await Promise.resolve() })
    const text = host.textContent ?? ''
    expect(text).toContain("This workspace's split could not be loaded, so the default (65, 10 and 25) is shown.")
    expect(text).not.toContain('This workspace uses the default split')
    // A fallback is not the split new briefs use, so the page does not say it is.
    expect(text).not.toContain('New and rebuilt briefs use it')
  } finally {
    done()
  }
})

it('links a guest to How scores work too, from the Explain panel', async () => {
  vi.spyOn(session, 'useSignedIn').mockReturnValue({
    user: { id: 'u1', email: 'sam@example.com', name: 'Sam' },
    workspace: { id: 'w1', name: 'My workspace', role: 'guest' },
  } as never)
  vi.spyOn(session, 'useCan').mockReturnValue((action) => action === 'see' || action === 'read' || action === 'write')
  const brief = makeBrief({ coverage: 0.7, usage: 0.1, structure: 0.2 })
  const { host, done } = await mount(<MemoryRouter><ScoreEvidence brief={brief} result={score(brief, [{ type: 'p', text: 'Gutters.' }])} target={80} /></MemoryRouter>)
  try {
    expect(host.textContent).toContain('This brief weights coverage 70, usage 10, structure 20.')
    expect(host.querySelector('a[href="/how-scores-work"]')?.textContent).toBe('How scores work')
  } finally {
    done()
  }
})

it('never asks for the workspace split for a guest who opens How scores work, and claims none', async () => {
  vi.spyOn(session, 'useCan').mockReturnValue((action) => action === 'see' || action === 'read' || action === 'write')
  const settings = vi.fn(async () => defaults)
  const { host, done } = await mountScoring(settings)
  try {
    await act(async () => { await Promise.resolve() })
    expect(settings).not.toHaveBeenCalled()
    const text = host.textContent ?? ''
    expect(text).toContain("These are the default shares. Each brief's Explain panel gives the split its score uses.")
    expect(text).not.toContain('This workspace uses')
    expect(host.querySelector('a[href="/settings/scoring"]')).toBeNull()
  } finally {
    done()
  }
})

it('shows no worked numbers until the picked brief has loaded, and offers a retry when it fails', async () => {
  let fail = true
  const weights = { coverage: 0.65, usage: 0.1, structure: 0.25 }
  const ok = { id: 'b1', target: 80, data: makeBrief(weights), draft: { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Clean gutters safely.' }] }] }, seo_title: '', description: '' } } as unknown as BriefFull
  const { host, done } = await mountScoring(async () => defaults, async () => {
    if (fail) throw new Error('offline')
    return ok
  })
  try {
    await act(async () => { await Promise.resolve() })
    await act(async () => { await Promise.resolve() })
    const scoreCell = () => [...host.querySelectorAll('tr')].find((r) => r.textContent?.startsWith('Score'))?.lastElementChild?.textContent
    expect(host.textContent).toContain('This brief could not be loaded.')
    expect(scoreCell()).toBe('–')
    fail = false
    const retry = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Try again')!
    await act(async () => { retry.click() })
    await act(async () => { await Promise.resolve() })
    expect(host.textContent).not.toContain('This brief could not be loaded.')
    expect(scoreCell()).toMatch(/^\d+$/)
  } finally {
    done()
  }
})

it('never shows the last brief\'s numbers under a newly picked brief while it loads', async () => {
  const weights = { coverage: 0.65, usage: 0.1, structure: 0.25 }
  const item = (id: string, keyword: string) => ({
    id, keyword, title: '', country: 'AU', language: 'en', device: 'desktop', status: 'ready', progress: '', error: '', target: 80,
    score: 72, weights, words: 4, started: true, shared_with: null, folder: null, tags: [], created: '2026-12-17T00:00:00Z', updated: '2026-12-17T00:00:00Z',
  }) as BriefPage['items'][number]
  const page = { items: [item('b1', 'first keyword'), item('b2', 'second keyword')], total: 2, page: 1, page_size: 200, counts: { all: 2, building: 0, choosing: 0, ready: 2, failed: 0, done: 0 }, stats: { briefs: 2, at_target: 0, with_writer: 0, average_score: 72 } } as BriefPage
  let failFirst = false
  const full = { ...item('b1', 'first keyword'), data: makeBrief(weights), draft: { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Clean gutters safely.' }] }] }, seo_title: '', description: '' } } as unknown as BriefFull
  vi.spyOn(session, 'useSession').mockReturnValue({
    user: { id: 'u1', email: 'sam@example.com', name: 'Sam' },
    workspace: { id: 'w1', name: 'My workspace' },
    meta: { builder: '0.7.1', scorer: '0.4.0', markets: [], search_ready: false, fallback_fetch_ready: false, language_ready: false },
    signOut: async () => {},
    setUser: () => {},
  })
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/settings') return defaults as never
    if (path.startsWith('/briefs?')) return page as never
    if (path === '/briefs/b1') {
      if (failFirst) throw new Error('offline')
      return full as never
    }
    if (path === '/briefs/b2') return new Promise(() => {}) as never
    throw new Error(`Unexpected GET ${path}`)
  })
  const { host, done } = await mount(<MemoryRouter><HowScoresWork /></MemoryRouter>)
  try {
    await act(async () => { await Promise.resolve() })
    await act(async () => { await Promise.resolve() })
    const scoreCell = () => [...host.querySelectorAll('tr')].find((r) => r.textContent?.startsWith('Score'))?.lastElementChild?.textContent
    expect(scoreCell()).toMatch(/^\d+$/)
    const trigger = host.querySelector<HTMLElement>('[aria-label="Brief"]')!
    await act(async () => { trigger.click() })
    const option = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent === 'second keyword')!
    await act(async () => { option.click() })
    await act(async () => { await Promise.resolve() })
    expect(trigger.textContent).toContain('second keyword')
    expect(scoreCell()).toBe('–')
    const coverage = () => [...host.querySelectorAll('tr')].find((r) => r.textContent?.startsWith('Coverage'))
    // No share, and no split borrowed from the workspace, until this brief's own result is in.
    expect([...coverage()!.children].slice(1).map((c) => c.textContent)).toEqual(['–', '–'])

    // Back to the first brief, whose second load fails: its old numbers are not shown, and a retry is.
    failFirst = true
    await act(async () => { trigger.click() })
    const first = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent === 'first keyword')!
    await act(async () => { first.click() })
    await act(async () => { await Promise.resolve() })
    await act(async () => { await Promise.resolve() })
    expect(scoreCell()).toBe('–')
    expect(host.textContent).toContain('This brief could not be loaded.')
    expect([...host.querySelectorAll('button')].some((b) => b.textContent === 'Try again')).toBe(true)
  } finally {
    done()
  }
})
