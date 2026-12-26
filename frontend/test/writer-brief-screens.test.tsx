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
import { uploadImages } from '../src/lib/image'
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
  score: null, words: 5, started: true, shared_with: null, created: draft.updated, updated: draft.updated,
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
/** Answers a save with this status instead of keeping it; true is 409, changed somewhere else. */
let refuse: (path: string) => boolean | number
/** Holds a save until the test lets it through. */
let hold: (path: string) => Promise<unknown> | null

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  // jsdom runs no workers, and the score is not what these tests look at.
  vi.stubGlobal('Worker', class { onmessage = null; postMessage() {} terminate() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }))
  // A first visit, so the writer's brief opens by itself.
  localStorage.clear()
  puts = []
  refuse = () => false
  hold = () => null
  vi.spyOn(api, 'put').mockImplementation(async (path: string, body?: unknown) => {
    puts.push({ path, text: JSON.stringify(body) })
    await hold(path)
    const refused = refuse(path)
    if (refused) throw new ApiError(refused === true ? 409 : refused, 'Not kept')
    return { revision: 2 } as never
  })
  vi.stubGlobal('confirm', () => true)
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
const editorOf = (label: string) => (host.querySelector(`.ProseMirror[aria-label="${label}"]`) as (HTMLElement & { editor: Editor }) | null)?.editor
const writerEditor = () => editorOf('Writer’s brief')
const draftEditor = () => editorOf('Draft')
const header = () => host.querySelector('[role="status"]')?.textContent ?? ''
const button = (text: string) => [...document.querySelectorAll('button')].find((b) => b.textContent === text || b.getAttribute('aria-label') === text) as HTMLButtonElement | undefined
const click = (text: string) => act(() => { button(text)!.click() })
const wait = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
/** A brief table pasted after the last line of the draft, as the browser hands it over. */
const pasteBriefTable = (editor: Editor) => act(() => {
  editor.commands.setTextSelection(editor.state.doc.content.size - 1)
  const html = '<table><tr><th>Brief</th><th></th></tr><tr><td>Audience</td><td>Home bakers on a budget</td></tr></table>'
  const event = new Event('paste') as ClipboardEvent
  Object.defineProperty(event, 'clipboardData', { value: { getData: (type: string) => (type === 'text/html' ? html : '') } })
  editor.view.pasteHTML(html, event)
})
const tablesIn = (editor: Editor) => {
  let n = 0
  editor.state.doc.forEach((node) => { if (node.type.name === 'table') n++ })
  return n
}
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

    expect(header()).not.toMatch(/^Saved/)
    expect(header()).toMatch(/writer’s brief/i)
    const leaving = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(leaving)
    expect(leaving.defaultPrevented).toBe(true)
  })
})

describe('moving a pasted brief table while the save is on its way', () => {
  const open = async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => full('a', 'Instructions A') as never)
    await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    pasteBriefTable(draftEditor()!)
    expect(button('Move to writer’s brief')).toBeDefined()
  }

  it('takes the table out of the draft and leaves both editors editable once it is saved', async () => {
    await open()
    const gate = later<void>()
    hold = (path) => (path.endsWith('/writer-brief') ? gate.promise : null)
    click('Move to writer’s brief')
    await wait()
    expect(button('Moving…')).toBeDefined()
    await act(async () => { gate.settle(); await vi.advanceTimersByTimeAsync(0) })
    expect(tablesIn(draftEditor()!)).toBe(0)
    expect(writerEditor()!.getText()).toContain('Home bakers')
    expect(draftEditor()!.isEditable).toBe(true)
    expect(writerEditor()!.isEditable).toBe(true)
  })

  it('keeps the table in the draft, and both editors editable, when the save is refused', async () => {
    await open()
    const gate = later<void>()
    hold = (path) => (path.endsWith('/writer-brief') ? gate.promise : null)
    refuse = (path) => (path.endsWith('/writer-brief') ? 413 : false)
    click('Move to writer’s brief')
    await wait()
    await act(async () => { gate.settle(); await vi.advanceTimersByTimeAsync(0) })
    expect(tablesIn(draftEditor()!)).toBe(1)
    expect(draftEditor()!.isEditable).toBe(true)
    expect(writerEditor()!.isEditable).toBe(true)
  })

  it('leaves a draft changed somewhere else meanwhile read only, with the table still in it', async () => {
    await open()
    act(() => { draftEditor()!.commands.insertContentAt(1, 'Fresh ') })
    const gate = later<void>()
    hold = (path) => (path.endsWith('/writer-brief') ? gate.promise : null)
    refuse = (path) => path.endsWith('/draft')
    click('Move to writer’s brief')
    await wait(SAVE_AFTER * 2)
    expect(header()).toMatch(/changed somewhere else/i)
    await act(async () => { gate.settle(); await vi.advanceTimersByTimeAsync(0) })
    expect(draftEditor()!.isEditable).toBe(false)
    expect(tablesIn(draftEditor()!)).toBe(1)
    expect(writerEditor()!.isEditable).toBe(true)
  })

  it('lets an image that finishes uploading meanwhile into the draft', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => full('a', 'Instructions A') as never)
    const sent = later<{ url: string }>()
    vi.spyOn(api, 'upload').mockImplementation(() => sent.promise as never)
    await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    const draft = draftEditor()!
    pasteBriefTable(draft)
    act(() => { uploadImages(draft, [new File(['x'], 'loaf.png', { type: 'image/png' })]) })
    const gate = later<void>()
    hold = (path) => (path.endsWith('/writer-brief') ? gate.promise : null)
    click('Move to writer’s brief')
    await wait()
    await act(async () => { sent.settle({ url: '/media/loaf.png' }); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { gate.settle(); await vi.advanceTimersByTimeAsync(0) })
    expect(JSON.stringify(draftEditor()!.getJSON())).toContain('/media/loaf.png')
  })
})

describe('leaving a brief whose writer’s brief was not kept', () => {
  const edited = async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => full(path === '/briefs/a' ? 'a' : 'b', path === '/briefs/a' ? 'Instructions A' : 'Instructions B') as never)
    refuse = (path) => path === '/briefs/a/writer-brief'
    const router = await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/b', '/briefs/a'])
    act(() => { writerEditor()!.commands.insertContent(' Due Friday.') })
    return router
  }

  it('asks first, and stays with the unsaved text when the person says no', async () => {
    const asked: string[] = []
    vi.stubGlobal('confirm', (message: string) => { asked.push(message); return false })
    const router = await edited()
    await act(async () => { void router.navigate(-1); await vi.advanceTimersByTimeAsync(0) })
    await settle()
    expect(puts.some((p) => p.path === '/briefs/a/writer-brief' && p.text.includes('Due Friday'))).toBe(true)
    expect(asked).toHaveLength(1)
    expect(router.state.location.pathname).toBe('/briefs/a')
    expect(writerEditor()!.getText()).toContain('Due Friday')
  })

  it('asks again after a conflict was already shown', async () => {
    const asked: string[] = []
    vi.stubGlobal('confirm', (message: string) => { asked.push(message); return false })
    const router = await edited()
    await wait(SAVE_AFTER * 2)
    expect(header()).toMatch(/writer’s brief changed somewhere else/i)
    await act(async () => { void router.navigate(-1); await vi.advanceTimersByTimeAsync(0) })
    await settle()
    expect(asked).toHaveLength(1)
    expect(router.state.location.pathname).toBe('/briefs/a')
  })

  it('goes without asking when everything was saved', async () => {
    const asked: string[] = []
    vi.stubGlobal('confirm', (message: string) => { asked.push(message); return false })
    const router = await edited()
    refuse = () => false
    await act(async () => { void router.navigate(-1); await vi.advanceTimersByTimeAsync(0) })
    await settle()
    expect(asked).toEqual([])
    expect(router.state.location.pathname).toBe('/briefs/b')
  })
})

describe('coming back to a brief before the next one has loaded', () => {
  it('opens the latest saved copy, not the one loaded before', async () => {
    let revision = 1
    const slowB = later<BriefFull>()
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
      if (path !== '/briefs/a') return slowB.promise as never
      const a = full('a', revision === 1 ? 'Instructions A' : 'Instructions A, due Friday')
      return { ...a, writer_brief: { ...a.writer_brief, revision } } as never
    })
    const router = await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    revision = 2
    await act(async () => { await router.navigate('/briefs/b') })
    // Nothing scores here, so only a first visit shows the writer's brief.
    localStorage.clear()
    await act(async () => { await router.navigate('/briefs/a') })
    await settle()
    expect(writerEditor()!.getText()).toContain('due Friday')
    await act(async () => { slowB.settle(full('b', 'Instructions B')); await vi.advanceTimersByTimeAsync(0) })
  })
})

describe('a late answer to a change made on the brief just left', () => {
  it('does not take the brief now open off the screen', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => full(path === '/briefs/a' ? 'a' : 'b', path === '/briefs/a' ? 'Instructions A' : 'Instructions B') as never)
    const patched = later<BriefFull>()
    vi.spyOn(api, 'patch').mockImplementation(() => patched.promise as never)
    const router = await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    click('More')
    await settle()
    click('Raise target')
    await act(async () => { await router.navigate('/briefs/b') })
    await settle()
    expect(writerEditor()!.getText()).toContain('Instructions B')
    await act(async () => { patched.settle({ ...full('a', 'Instructions A'), target: 75 }); await vi.advanceTimersByTimeAsync(0) })
    expect(writerEditor()?.getText()).toContain('Instructions B')
  })
})

describe('a writer’s brief changed somewhere else', () => {
  it('takes no change from its tools, which would never be saved', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => full('a', 'Instructions A') as never)
    refuse = (path) => path.endsWith('/writer-brief')
    await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    act(() => { writerEditor()!.commands.insertContent(' Due Friday.') })
    await wait(SAVE_AFTER * 2)
    expect(writerEditor()!.isEditable).toBe(false)
    act(() => { writerEditor()!.chain().setTextSelection({ from: 1, to: 5 }).setLink({ href: 'https://example.com' }).run() })
    expect(JSON.stringify(writerEditor()!.getJSON())).not.toContain('example.com')
  })

  it('still says so in the header when the draft was changed somewhere else too', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => full('a', 'Instructions A') as never)
    refuse = () => true
    await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/a'])
    act(() => { writerEditor()!.commands.insertContent(' Due Friday.') })
    act(() => { draftEditor()!.commands.insertContentAt(1, 'Fresh ') })
    act(() => { button('Hide brief')!.click() })
    await wait(SAVE_AFTER * 2)
    expect(header()).toMatch(/draft/i)
    expect(header()).toMatch(/writer’s brief/i)
  })
})

describe('what a copy of an image carries, as a person moves between links and briefs', () => {
  const ID = '0b2f6b0e-3c1d-4a5e-9f00-1234567890ab'
  const copied = (editor: Editor) => {
    editor.commands.selectAll()
    const put: Record<string, string> = {}
    const event = new Event('copy', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'clipboardData', { value: { clearData: () => {}, setData: (type: string, value: string) => { put[type] = value }, getData: () => '' } })
    editor.view.dom.dispatchEvent(event)
    return put['text/html'] ?? ''
  }
  const withImage = () => act(() => { draftEditor()!.commands.setContent({ type: 'doc', content: [{ type: 'image', attrs: { src: `/api/uploads/${ID}` } }] }) })
  const loaf = () => [new File(['x'], 'loaf.png', { type: 'image/png' })]

  for (const late of [false, true]) {
    it(`never gives link B what link A was given for an upload${late ? ', even when the answer comes after the move' : ''}`, async () => {
      vi.spyOn(api, 'get').mockImplementation(async (path: string) => ({
        ...shared('Instructions'),
        images: path === '/shared/tb' ? { [ID]: `/api/uploads/${ID}/link-b/key-b` } : {},
      }) as never)
      const answer = later<unknown>()
      vi.spyOn(api, 'upload').mockImplementation(() => answer.promise as never)
      const router = await mount([{ path: '/s/:token', element: <Shared /> }], ['/s/tb', '/s/ta'])
      act(() => { uploadImages(draftEditor()!, loaf()) })
      const made = { id: ID, url: `/api/uploads/${ID}`, outside: `/api/uploads/${ID}/link-a/key-a` }
      if (!late) await act(async () => { answer.settle(made); await vi.advanceTimersByTimeAsync(0) })

      await act(async () => { await router.navigate(-1) })
      await settle()
      if (late) await act(async () => { answer.settle(made); await vi.advanceTimersByTimeAsync(0) })
      withImage()

      const copy = copied(draftEditor()!)
      expect(copy).toContain(`/api/uploads/${ID}/link-b/key-b`)
      expect(copy).not.toContain('key-a')
    })
  }

  it('never gives brief B the key an upload to brief A was given', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => ({ ...full(path.slice(-1), 'Instructions'), images: {} }) as never)
    const answer = later<unknown>()
    vi.spyOn(api, 'upload').mockImplementation(() => answer.promise as never)
    const router = await mount([{ path: '/briefs/:id', element: <BriefEditor /> }], ['/briefs/b', '/briefs/a'])
    act(() => { uploadImages(draftEditor()!, loaf()) })
    await act(async () => { await router.navigate(-1) })
    await settle()
    await act(async () => { answer.settle({ id: ID, url: `/api/uploads/${ID}`, outside: `/api/uploads/${ID}/key-a` }); await vi.advanceTimersByTimeAsync(0) })
    withImage()
    expect(copied(draftEditor()!)).not.toContain('key-a')
  })

  it('learns the writer’s copy of an image put back after the page loaded, from the save', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => ({ ...shared('Instructions'), images: {} }) as never)
    vi.mocked(api.put).mockImplementation(async (path: string) => ({
      revision: 2,
      images: path === '/shared/ta/draft' ? { [ID]: `/api/uploads/${ID}/link-a/key-a` } : {},
    }) as never)
    await mount([{ path: '/s/:token', element: <Shared /> }], ['/s/ta'])
    withImage()
    // Saved at once, not after the usual pause, so a copy made straight away carries it.
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(vi.mocked(api.put)).toHaveBeenCalledWith('/shared/ta/draft', expect.anything())
    expect(copied(draftEditor()!)).toContain(`/api/uploads/${ID}/link-a/key-a`)
  })

  it('waits for the save before Copy draft exports an image put back after the page loaded', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => ({ ...shared('Instructions'), images: {} }) as never)
    const answer = later<unknown>()
    vi.mocked(api.put).mockImplementation(() => answer.promise as never)
    const write = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { write }, configurable: true })
    vi.stubGlobal('ClipboardItem', class { constructor(public items: Record<string, Blob>) {} })
    await mount([{ path: '/s/:token', element: <Shared /> }], ['/s/ta'])
    withImage()
    await act(async () => { document.querySelector<HTMLButtonElement>('button[aria-label="Export"]')!.click(); await vi.advanceTimersByTimeAsync(0) })
    act(() => { [...document.querySelectorAll('button')].find((b) => b.textContent === 'Copy draft')!.click() })
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(write).not.toHaveBeenCalled()
    await act(async () => { answer.settle({ revision: 2, images: { [ID]: `/api/uploads/${ID}/link-a/key-a` } }); await vi.advanceTimersByTimeAsync(0) })
    expect(write).toHaveBeenCalledOnce()
    const [[item]] = write.mock.calls[0] as unknown as [[{ items: Record<string, Blob> }]]
    expect(await item.items['text/html'].text()).toContain(`/api/uploads/${ID}/link-a/key-a`)
    vi.unstubAllGlobals()
  })
})
