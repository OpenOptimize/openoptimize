// @vitest-environment jsdom
// The editor screens mounted in a router, as a person moves between briefs and links.
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import type { Editor, JSONContent } from '@tiptap/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { brief as built } from '../../packages/scorer/test/fixture'
import { api, ApiError } from '../src/lib/api'
import { SAVE_AFTER } from '../src/lib/autosave'
import type { BriefFull, SharedBrief } from '../src/lib/types'
import { BriefEditor } from '../src/screens/BriefEditor'
import { Shared } from '../src/screens/Shared'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const doc = (text: string): JSONContent => ({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text }] }] })
const draft = { doc: doc('Feed the starter with flour.'), seo_title: '', description: '', revision: 1, score: null, words: 5, scorer: 'test', updated: '2026-12-01T00:00:00Z' }
const full = (id: string, instructions: string): BriefFull => ({
  id, keyword: `keyword ${id}`, title: '', country: 'AU', language: 'en', device: 'desktop', status: 'ready', progress: '', error: '', target: 70,
  score: null, words: 5, shared_with: null, created: draft.updated, updated: draft.updated,
  data: built, draft, also: [], found: [], pages: [], terms_added: [], max_upload_bytes: 1000,
  writer_brief: { doc: doc(instructions), revision: 1 },
} as unknown as BriefFull)
const shared = (instructions: string): SharedBrief => ({
  keyword: 'shared keyword', country: 'AU', status: 'ready', target: 70, can_edit: true, can_edit_brief: true, label: '',
  data: built, draft, writer_brief: { doc: doc(instructions), revision: 1 }, max_upload_bytes: 1000,
})

/** A promise the test settles when it chooses: a slow network. */
function later<T>() {
  let settle!: (value: T) => void
  const promise = new Promise<T>((resolve) => { settle = resolve })
  return { promise, settle }
}

let root: Root | undefined
let host: HTMLDivElement
let puts: { path: string; text: string }[]
let refuse: (path: string) => boolean

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  // jsdom runs no workers, and the score is not what these tests look at.
  vi.stubGlobal('Worker', class { onmessage = null; postMessage() {} terminate() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }))
  puts = []
  refuse = () => false
  vi.spyOn(api, 'put').mockImplementation(async (path: string, body?: unknown) => {
    puts.push({ path, text: JSON.stringify(body) })
    if (refuse(path)) throw new ApiError(409, 'Changed somewhere else')
    return { revision: 2 } as never
  })
  host = document.createElement('div')
  document.body.appendChild(host)
})
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })
const writerEditor = () => (host.querySelector('.ProseMirror[aria-label="Writer’s brief"]') as (HTMLElement & { editor: Editor }) | null)?.editor
const mount = async (routes: { path: string; element: React.ReactNode }[], entries: string[]) => {
  const router = createMemoryRouter(routes, { initialEntries: entries, initialIndex: entries.length - 1 })
  root = createRoot(host)
  await act(async () => root!.render(<RouterProvider router={router} />))
  await settle()
  return router
}

describe('moving between briefs before the writer’s brief is saved', () => {
  it('saves brief A’s instructions to brief A, never to brief B', async () => {
    const slowB = later<BriefFull>()
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => (path === '/briefs/a' ? full('a', 'Instructions A') : slowB.promise) as never)
    // Brief B was open before, so the browser's back button goes to it.
    const router = await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/b', '/briefs/a'])
    const editor = writerEditor()!
    expect(editor.getText()).toContain('Instructions A')
    act(() => { editor.commands.insertContent(' Due Friday.') })

    await act(async () => { await router.navigate(-1) })
    await act(async () => { await vi.advanceTimersByTimeAsync(SAVE_AFTER * 2) })
    await act(async () => { slowB.settle(full('b', 'Instructions B')); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { await vi.advanceTimersByTimeAsync(SAVE_AFTER * 2) })

    const toB = puts.filter((p) => p.path.startsWith('/briefs/b/'))
    expect(toB).toEqual([])
    expect(puts.some((p) => p.path === '/briefs/a/writer-brief' && p.text.includes('Due Friday'))).toBe(true)
    expect(writerEditor()?.getText()).toContain('Instructions B')
  })
})

describe('a slow answer for the brief just left', () => {
  it('does not replace the brief now open', async () => {
    const slowA = later<BriefFull>()
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => (path === '/briefs/a' ? slowA.promise : full('b', 'Instructions B')) as never)
    const router = await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/b', '/briefs/a'])
    await act(async () => { await router.navigate(-1) })
    await settle()
    expect(writerEditor()?.getText()).toContain('Instructions B')
    await act(async () => { slowA.settle(full('a', 'Instructions A')); await vi.advanceTimersByTimeAsync(0) })
    expect(writerEditor()?.getText()).toContain('Instructions B')
  })
})

describe('moving between shared links', () => {
  it('shows the new link’s writer’s brief and saves the old one to its own link', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => shared(path === '/shared/ta' ? 'Instructions A' : 'Instructions B') as never)
    const router = await mount([{ path: '/s/:token', element: <Shared /> }], ['/s/tb', '/s/ta'])
    const editor = writerEditor()!
    expect(editor.getText()).toContain('Instructions A')
    act(() => { editor.commands.insertContent(' Due Friday.') })

    await act(async () => { await router.navigate(-1) })
    await settle()
    await act(async () => { await vi.advanceTimersByTimeAsync(SAVE_AFTER * 2) })

    expect(puts.filter((p) => p.path.startsWith('/shared/tb/'))).toEqual([])
    expect(puts.some((p) => p.path === '/shared/ta/writer-brief' && p.text.includes('Due Friday'))).toBe(true)
    expect(writerEditor()?.getText()).toContain('Instructions B')
    expect(writerEditor()?.getText()).not.toContain('Instructions A')
  })
})

describe('a writer’s brief changed somewhere else, with the side panel hidden', () => {
  it('says so in the header and warns before the page closes', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => full('a', 'Instructions A') as never)
    refuse = (path) => path.endsWith('/writer-brief')
    await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    const editor = writerEditor()!
    act(() => { editor.commands.insertContent(' Due Friday.') })
    act(() => { (host.querySelector('button[aria-label="Hide brief"]') as HTMLButtonElement).click() })
    expect(writerEditor()).toBeUndefined()
    await act(async () => { await vi.advanceTimersByTimeAsync(SAVE_AFTER * 2) })
    expect(puts.at(-1)?.path).toBe('/briefs/a/writer-brief')

    const header = host.querySelector('[role="status"]')?.textContent ?? ''
    expect(header).not.toMatch(/^Saved/)
    expect(header).toMatch(/writer’s brief/i)
    const leaving = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(leaving)
    expect(leaving.defaultPrevented).toBe(true)
  })
})
