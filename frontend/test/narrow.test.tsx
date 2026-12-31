// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { score, type Brief } from '@openoptimize/scorer'
import { brief as built } from '../../packages/scorer/test/fixture'
import { BriefPanel } from '../src/components/BriefPanel'
import { Head } from '../src/components/Head'
import { PagesPanel } from '../src/components/Pages'
import { Dialog, DialogContent, DialogTitle } from '../src/components/ui/dialog'
import { Workbench } from '../src/components/Workbench'
import { api, ApiError } from '../src/lib/api'
import { SAVE_AFTER } from '../src/lib/autosave'
import { SessionGate } from '../src/lib/session'
import { Briefs } from '../src/screens/Briefs'
import { People } from '../src/screens/People'
import { HowScoresWork } from '../src/screens/HowScoresWork'
import { SharedLinks } from '../src/screens/SharedLinks'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
async function mount(node: React.ReactNode) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => root?.render(node))
  return host
}
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

describe('narrow-window layout', () => {
  it('omits the empty action wrapper in Head when there are no actions', () => {
    const plain = renderToStaticMarkup(<Head title="Account" sub="Details" />)
    expect(plain).not.toContain('ml-auto')
    const withAction = renderToStaticMarkup(<Head title="People" sub="Details"><button>Invite</button></Head>)
    expect(withAction).toContain('Invite')
    expect(withAction).toContain('max-sm:basis-full')
  })

  it('keeps wide lists inside keyboard-scrollable regions on Briefs, SharedLinks and People', async () => {
    const get = vi.spyOn(api, 'get')
    // The folders and tags load first, then the page.
    get.mockResolvedValueOnce([]).mockResolvedValueOnce([])
    get.mockResolvedValueOnce({
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      counts: { all: 0, building: 0, choosing: 0, ready: 0, failed: 0, done: 0 },
      stats: { briefs: 0, at_target: 0, with_writer: 0, average_score: null },
    })
    let host = await mount(<MemoryRouter><Briefs /></MemoryRouter>)
    expect(host.querySelector('[role="region"][tabindex="0"][aria-label="Briefs list"]')).not.toBeNull()

    act(() => root?.unmount())
    document.body.innerHTML = ''
    get.mockResolvedValueOnce([])
    host = await mount(<MemoryRouter><SharedLinks /></MemoryRouter>)
    expect(host.querySelector('[role="region"][tabindex="0"][aria-label="Shared links"]')).not.toBeNull()

    act(() => root?.unmount())
    document.body.innerHTML = ''
    get.mockResolvedValueOnce({ me: 'u1', can_manage: true, can_own: true, my_role: 'owner', members: [], removed: [], invites: [] })
    host = await mount(<MemoryRouter><People /></MemoryRouter>)
    expect(host.querySelector('[role="region"][tabindex="0"][aria-label="Workspace people"]')).not.toBeNull()
  })

  it('gives the How scores work coverage credit table a named, keyboard-focusable scroll region', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
      if (path === '/session') {
        return { setup_needed: false, user: { id: 'u1', email: 'a@example.com', name: 'A', role: 'owner' }, workspace: { id: 'w1', name: 'W' } } as never
      }
      if (path === '/meta') return { builder: '0.6', scorer: '0.6' } as never
      if (path === '/settings') {
        const split = { coverage: 65, usage: 10, structure: 25 }
        return { can_manage: true, score_split: split, default_score_split: split, ai_score_split: { coverage: 70, opening: 20, quotable: 10 }, default_ai_score_split: { coverage: 70, opening: 20, quotable: 10 } } as never
      }
      return { items: [], total: 0, page: 1, page_size: 200, counts: { all: 0, building: 0, choosing: 0, ready: 0, failed: 0, done: 0 }, stats: { briefs: 0, at_target: 0, with_writer: 0, average_score: null } } as never
    })
    const host = await mount(
      <MemoryRouter>
        <SessionGate setup={() => null} signIn={() => null}>
          <HowScoresWork />
        </SessionGate>
      </MemoryRouter>,
    )
    const region = host.querySelector('[role="region"][tabindex="0"][aria-label="Coverage credit by uses"]')
    expect(region).not.toBeNull()
    expect(region?.className).toContain('outline-none')
    expect(region?.className).toContain('focus-visible:ring-2')
    expect(region?.className).toContain('focus-visible:ring-inset')
    expect(region?.className).toContain('focus-visible:ring-ring')
    expect(region?.querySelector('table')).not.toBeNull()
  })

  it('reserves readable keyword width in SharedLinks rows', async () => {
    vi.spyOn(api, 'get').mockResolvedValueOnce([
      { id: 'l1', brief_id: 'b1', keyword: 'How to clean gutters', label: 'Alex', token: 't1', can_edit: true, can_edit_brief: false, created: '2026-12-01T00:00:00Z', last_used: null, revoked: null },
      { id: 'l2', brief_id: 'b2', keyword: 'How to clean windows', label: 'Alex', token: 't2', can_edit: true, can_edit_brief: false, created: '2026-12-01T00:00:00Z', last_used: null, revoked: null },
    ]).mockResolvedValueOnce([])
    const host = await mount(<MemoryRouter><SharedLinks /></MemoryRouter>)
    const wrapper = host.querySelector('[role="region"][aria-label="Shared links"] > div')
    expect(wrapper?.className).toContain('min-w-[1100px]')
    const links = [...host.querySelectorAll('a')]
    expect(links.map((a) => a.textContent)).toEqual(['How to clean gutters', 'How to clean windows'])
    for (const a of links) expect(a.className).toContain('min-w-[160px]')
  })

  it('wraps autosave failure status below the header row at phone widths so actions stay reachable', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.stubGlobal('Worker', class { onmessage = null; postMessage() {} terminate() {} })
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(width < 64rem)', media: query, addEventListener() {}, removeEventListener() {} }))
    try {
      const save = vi.fn().mockRejectedValue(new ApiError(503, 'Offline'))
      const draft = { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Hello' }] }] }, seo_title: '', description: '', revision: 1, score: null, words: 1, scorer: 'test', updated: '2026-12-01T00:00:00Z' }
      const router = createMemoryRouter([{
        path: '/',
        element: (
          <Workbench
            ai={{ weights: { coverage: 70, opening: 20, quotable: 10 }, pages: null }}
            brief={built}
            keyword="how to clean gutters"
            target={70}
            draft={draft}
            canEdit
            save={save}
            crumb={<><span>Briefs</span><span>/</span></>}
          />
        ),
      }], { initialEntries: ['/'] })
      const host = await mount(<RouterProvider router={router} />)
      const editorEl = host.querySelector('.ProseMirror[aria-label="Draft"]') as (HTMLElement & { editor?: { commands: { insertContent: (t: string) => void } } }) | null
      act(() => { editorEl?.editor?.commands.insertContent(' world') })
      await act(async () => { await vi.advanceTimersByTimeAsync(SAVE_AFTER + 100) })

      const status = host.querySelector('[role="status"]')
      expect(status?.textContent).toContain('Not saved. Trying again…')
      expect(status?.className).toContain('max-sm:order-last')
      expect(status?.className).toContain('max-sm:basis-full')
      expect(host.querySelector('button[aria-label="Score not known yet. Open the brief."]')).not.toBeNull()
      expect(host.querySelector('span.hidden.md\\:contents')?.textContent).toBe('Briefs/')
    } finally {
      vi.unstubAllGlobals()
      vi.useRealTimers()
    }
  })

  it('keeps BriefPanel interactive and scopes full-panel scrolling to the narrow drawer', async () => {
    const result = score(built, [{ kind: 'p', text: 'Feed the sourdough starter with flour and water. Stir the flour in well.' }])
    const host = await mount(<BriefPanel brief={built} result={result} target={70} />)
    expect(host.querySelector('.brief-panel')).not.toBeNull()
    const termsBefore = host.querySelectorAll('.brief-terms .tag').length
    expect(termsBefore).toBeGreaterThan(0)

    // The switch lists only the terms not yet in range, and puts them all back.
    const todo = host.querySelector('.brief-filter [role="switch"]') as HTMLButtonElement
    await act(async () => { todo.click() })
    expect(todo.getAttribute('aria-checked')).toBe('true')
    // The draft uses some of the terms and not others, so the list gets shorter without emptying.
    const stillToDo = host.querySelectorAll('.brief-terms .tag').length
    expect(stillToDo).toBeGreaterThan(0)
    expect(stillToDo).toBeLessThan(termsBefore)
    expect(host.querySelector('.brief-terms .tag[data-status="ok"]')).toBeNull()
    await act(async () => { todo.click() })
    expect(host.querySelectorAll('.brief-terms .tag').length).toBe(termsBefore)

    // The target keyword sits above the terms and opens its own view.
    const keyword = host.querySelector('[data-opens="keyword:0"]') as HTMLButtonElement
    await act(async () => { keyword.click() })
    expect(host.textContent).toContain('Main keyword')
    await act(async () => { (host.querySelector('button[aria-label="Back"]') as HTMLButtonElement).click() })
    expect(host.querySelectorAll('.brief-terms .tag').length).toBe(termsBefore)

    // Opening a term shows its evidence and Back returns to the scrollable brief body.
    const firstTerm = host.querySelector('.brief-terms .tag') as HTMLButtonElement
    await act(async () => { firstTerm.click() })
    expect(host.querySelector('.h-12 .font-semibold')?.textContent).toBe('Term')
    const back = host.querySelector('button[aria-label="Back"]') as HTMLButtonElement
    await act(async () => { back.click() })
    expect(host.querySelector('.brief-body .brief-terms')).not.toBeNull()

    // A short panel scrolls as a whole at every width, with the filter bar pinned once reached. The
    // layout itself is checked in a real browser (e2e/brief-scroll.pw.ts).
    const css = readFileSync(path.resolve(import.meta.dirname, '../src/styles/base.css'), 'utf8')
    expect(css).toMatch(/\.brief-panel\s*\{\s*container-type:\s*size;\s*\}\s*@container\s*\(max-height:\s*600px\)[\s\S]*\.brief-body\s*\{\s*overflow-y:\s*auto;\s*\}[\s\S]*\.brief-terms\s*\{\s*flex:\s*none;\s*overflow:\s*visible;\s*\}[\s\S]*\.brief-filter\s*\{\s*position:\s*sticky;/)
    expect(css).not.toMatch(/@media[^{]*\{\s*\.brief-panel/)
  })

  it('scopes PagesPanel rebuild footer wrapping to phone widths', () => {
    const brief = {
      keyword: 'how to clean gutters',
      competitors: [1, 2, 3].map((rank) => ({ rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: `Page ${rank}`, words: 800, subheadings: 2, excluded: null, score: 60 })),
    } as Brief
    const html = renderToStaticMarkup(<PagesPanel brief={brief} error="" rebuild={async () => {}} />)
    expect(html).toContain('max-sm:flex-wrap')
    expect(html).not.toContain('flex flex-wrap items-center gap-3 border-t')
  })

  it('bounds dialogs to the viewport height so tall dialogs can scroll', async () => {
    await mount(
      <Dialog open>
        <DialogContent>
          <DialogTitle>Share with a writer</DialogTitle>
        </DialogContent>
      </Dialog>,
    )
    const popup = document.body.querySelector('[data-slot="dialog-content"]')
    expect(popup?.className).toContain('max-h-[calc(100dvh-2rem)]')
    expect(popup?.className).toContain('overflow-y-auto')
    expect(popup?.className).toContain('overscroll-contain')
  })
})
