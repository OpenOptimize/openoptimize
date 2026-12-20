// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { expect, it, vi } from 'vitest'
import { brief } from '../../packages/scorer/test/fixture'
import { api, ApiError } from '../src/lib/api'
import type { BriefFull } from '../src/lib/types'
import { BriefEditor } from '../src/screens/BriefEditor'
import { ImportPageDialog } from '../src/components/ImportPageDialog'

vi.mock('../src/score/useScore', async (load) => ({
  ...await load<typeof import('../src/score/useScore')>(),
  useScore: () => null,
}))

it('imports a page into a new draft, saves its structure and opens it in the editor', async () => {
  const updated = brief.fetchedAt
  const sample: BriefFull = {
    id: 'sample', keyword: brief.keyword, title: '', country: 'AU', language: 'en', device: 'desktop',
    status: 'ready', progress: '', error: '', target: 70, score: null, words: 0, started: false, shared_with: null,
    created: updated, updated, data: brief, also: [], found: [], pages: [], terms_added: [], max_upload_bytes: 0,
    draft: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, seo_title: '', description: 'Starter care', revision: 0, score: null, words: 0, scorer: '', updated },
    writer_brief: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 },
  }
  const get = vi.spyOn(api, 'get').mockResolvedValue(sample)
  const job = { id: 'job', progress: '', error: '' }
  const post = vi.spyOn(api, 'postUnasked')
    .mockRejectedValueOnce(new ApiError(400, 'Enter a public web address starting with http:// or https://.'))
    .mockResolvedValueOnce({ ...job, status: 'failed', html: null, error: 'We couldn’t read that page.' })
    .mockResolvedValueOnce({
      ...job,
      status: 'done',
      html: '<h1>Refreshing a sourdough starter</h1><h2>How to feed it</h2>'
        + '<p>Open the <a href="https://article.example/guide">guide</a>.</p><ul><li>Flour</li></ul>'
        + '<table><tr><th>Ingredient</th></tr><tr><td>Flour</td></tr></table>'
        + '<img src="https://article.example/starter.jpg" alt="A jar of sourdough starter">',
    })
  const save = vi.spyOn(api, 'put').mockResolvedValue({ revision: 1, score: 12, words: 19, scorer: 'test', updated })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    const router = createMemoryRouter([{ path: '/briefs/:id', element: <BriefEditor /> }], { initialEntries: ['/briefs/sample'] })
    await act(async () => root.render(<RouterProvider router={router} />))
    const trigger = [...host.querySelectorAll('button')].find((button) => button.textContent === 'Import from URL')
    expect(trigger, host.textContent ?? '').toBeDefined()
    await act(async () => trigger?.click())
    const dialog = document.querySelector('[role="dialog"]')
    const description = document.getElementById(dialog!.getAttribute('aria-describedby')!)
    expect(description?.textContent).toContain(
      'If we can’t read the page directly, we use the configured page-fetch service.',
    )
    const input = dialog!.querySelector('input')!
    const url = 'https://article.example/starter'
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, url)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    const submit = () => dialog!.querySelector<HTMLButtonElement>('button[type="submit"]')!.click()
    await act(async () => submit())
    expect(dialog!.querySelector('[role="alert"]')?.textContent).toContain('Enter a public web address')
    await act(async () => submit())
    expect(dialog!.querySelector('[role="alert"]')?.textContent).toBe('We couldn’t read that page.')
    expect(dialog!.querySelector('button[type="submit"]')?.textContent).toBe('Try again')
    expect(save).not.toHaveBeenCalled()

    const title = host.querySelector<HTMLInputElement>('input[maxlength="300"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(title, 'How to feed a starter')
      title.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => submit())
    expect(post).toHaveBeenLastCalledWith('/briefs/sample/draft/import', { url })
    expect(save).toHaveBeenCalledWith('/briefs/sample/draft', expect.objectContaining({
      revision: 0,
      seo_title: 'How to feed a starter',
      description: 'Starter care',
      doc: expect.objectContaining({
        type: 'doc',
        content: ['heading', 'heading', 'paragraph', 'bulletList', 'table', 'image']
          .map((type) => expect.objectContaining({ type })),
      }),
    }))
    const draft = host.querySelector('.tiptap')
    expect(draft?.querySelector('h1')?.textContent).toBe('Refreshing a sourdough starter')
    expect(draft?.querySelector('a')?.getAttribute('href')).toBe('https://article.example/guide')
    expect(draft?.querySelector('img')?.getAttribute('src')).toBe('https://article.example/starter.jpg')
    expect(host.textContent).not.toContain('Import from URL')
  } finally {
    act(() => root.unmount())
    host.remove()
    get.mockRestore()
    post.mockRestore()
    save.mockRestore()
    vi.unstubAllGlobals()
  }
})

it('can be closed while an import is still running, and stops it', async () => {
  let signal: AbortSignal | undefined
  const onImport = vi.fn((_url: string, onProgress: (text: string) => void, given: AbortSignal) => {
    signal = given
    onProgress('Reading the page…')
    return new Promise<void>(() => {})
  })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    await act(async () => root.render(<ImportPageDialog onImport={onImport} />))
    await act(async () => host.querySelector('button')!.click())
    const dialog = document.querySelector('[role="dialog"]')!
    const input = dialog.querySelector('input')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'https://article.example/')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => dialog.querySelector<HTMLButtonElement>('button[type="submit"]')!.click())
    expect(dialog.querySelector('[role="status"]')?.textContent).toBe('Reading the page…')
    await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(signal?.aborted).toBe(true)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  } finally {
    await act(async () => root.unmount())
    host.remove()
    vi.unstubAllGlobals()
  }
})

it('stays open, and keeps the draft and its fields still, while the imported page is saved', async () => {
  const updated = brief.fetchedAt
  const sample: BriefFull = {
    id: 'sample', keyword: brief.keyword, title: '', country: 'AU', language: 'en', device: 'desktop',
    status: 'ready', progress: '', error: '', target: 70, score: null, words: 0, shared_with: null,
    created: updated, updated, data: brief, also: [], found: [], pages: [], terms_added: [], max_upload_bytes: 0,
    draft: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, seo_title: '', description: '', revision: 0, score: null, words: 0, scorer: '', updated },
    writer_brief: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 },
  }
  const get = vi.spyOn(api, 'get').mockResolvedValue(sample)
  const post = vi.spyOn(api, 'postUnasked').mockResolvedValue({ id: 'job', progress: '', error: '', status: 'done', html: '<h1>Imported</h1>' })
  let finish: () => void = () => {}
  const save = vi.spyOn(api, 'put').mockImplementation(() => new Promise((ok) => {
    finish = () => ok({ revision: 1, score: 12, words: 1, scorer: 'test', updated })
  }))
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    const router = createMemoryRouter([{ path: '/briefs/:id', element: <BriefEditor /> }], { initialEntries: ['/briefs/sample'] })
    await act(async () => root.render(<RouterProvider router={router} />))
    await act(async () => [...host.querySelectorAll('button')].find((b) => b.textContent === 'Import from URL')!.click())
    const dialog = document.querySelector('[role="dialog"]')!
    const input = dialog.querySelector('input')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'https://article.example/')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => dialog.querySelector<HTMLButtonElement>('button[type="submit"]')!.click())
    expect(save).toHaveBeenCalledTimes(1)
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('Saving the draft')
    await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    expect(host.querySelector<HTMLInputElement>('input[maxlength="300"]')!.disabled).toBe(true)
    expect(host.querySelector('.tiptap')!.getAttribute('contenteditable')).toBe('false')
    await act(async () => finish())
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(host.querySelector('.tiptap h1')?.textContent).toBe('Imported')
    expect(host.querySelector<HTMLInputElement>('input[maxlength="300"]')!.disabled).toBe(false)
    expect(host.querySelector('.tiptap')!.getAttribute('contenteditable')).toBe('true')
    expect(save).toHaveBeenCalledTimes(1)
  } finally {
    act(() => root.unmount())
    host.remove()
    get.mockRestore()
    post.mockRestore()
    save.mockRestore()
    vi.unstubAllGlobals()
  }
})

async function openAndSubmit(host: HTMLElement, url = 'https://article.example/') {
  await act(async () => [...host.querySelectorAll('button')].find((b) => b.textContent === 'Import from URL')!.click())
  const dialog = document.querySelector('[role="dialog"]')!
  const input = dialog.querySelector('input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, url)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await act(async () => dialog.querySelector<HTMLButtonElement>('button[type="submit"]')!.click())
  return dialog
}

it('will not import while an image is still uploading, so the upload cannot replace the import', async () => {
  const updated = brief.fetchedAt
  const sample: BriefFull = {
    id: 'sample', keyword: brief.keyword, title: '', country: 'AU', language: 'en', device: 'desktop',
    status: 'ready', progress: '', error: '', target: 70, score: null, words: 0, shared_with: null,
    created: updated, updated, data: brief, also: [], found: [], pages: [], terms_added: [], max_upload_bytes: 1_000_000,
    draft: { doc: { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 } }, { type: 'paragraph' }] }, seo_title: '', description: '', revision: 0, score: null, words: 0, scorer: '', updated },
    writer_brief: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 },
  }
  const get = vi.spyOn(api, 'get').mockResolvedValue(sample)
  const post = vi.spyOn(api, 'postUnasked').mockResolvedValue({ id: 'job', progress: '', error: '', status: 'done', html: '<h1>Imported</h1>' })
  let arrive: () => void = () => {}
  const upload = vi.spyOn(api, 'upload').mockImplementation(() => new Promise((ok) => { arrive = () => ok({ url: '/api/uploads/jar' }) }))
  const save = vi.spyOn(api, 'put').mockResolvedValue({ revision: 1, score: 12, words: 1, scorer: 'test', updated })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    const router = createMemoryRouter([{ path: '/briefs/:id', element: <BriefEditor /> }], { initialEntries: ['/briefs/sample'] })
    await act(async () => root.render(<RouterProvider router={router} />))
    await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="Image"]')!.click())
    const picker = document.querySelector<HTMLInputElement>('input[type="file"]')!
    Object.defineProperty(picker, 'files', { value: [new File(['x'], 'jar.png', { type: 'image/png' })] })
    await act(async () => picker.dispatchEvent(new Event('change', { bubbles: true })))
    expect(upload).toHaveBeenCalledTimes(1)
    const dialog = await openAndSubmit(host)
    expect(dialog.querySelector('[role="alert"]')?.textContent).toContain('still uploading')
    expect(save).not.toHaveBeenCalled()
    await act(async () => arrive())
    expect(host.querySelector('.tiptap img')).not.toBeNull()
  } finally {
    act(() => root.unmount())
    host.remove()
    get.mockRestore()
    post.mockRestore()
    upload.mockRestore()
    save.mockRestore()
    vi.unstubAllGlobals()
  }
})

it('lets only the import running now change whether the dialog can close', async () => {
  const runs: { signal: AbortSignal; hold: () => void; finish: () => void }[] = []
  const onImport = vi.fn((_url: string, _progress: (text: string) => void, signal: AbortSignal, hold: () => void) =>
    new Promise<void>((finish) => { runs.push({ signal, hold, finish }) }))
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const escape = () => act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
  try {
    await act(async () => root.render(<ImportPageDialog onImport={onImport} />))
    await openAndSubmit(host)
    await escape()
    expect(runs[0]!.signal.aborted).toBe(true)
    await openAndSubmit(host)
    await act(async () => runs[1]!.hold())
    // The cancelled import finishes late, while the newer one is saving.
    await act(async () => runs[0]!.finish())
    await escape()
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    expect(runs[1]!.signal.aborted).toBe(false)
  } finally {
    await act(async () => root.unmount())
    host.remove()
    vi.unstubAllGlobals()
  }
})

it('stops an import when the editor is left', async () => {
  let signal: AbortSignal | undefined
  const onImport = vi.fn((_url: string, _progress: (text: string) => void, given: AbortSignal) => {
    signal = given
    return new Promise<void>(() => {})
  })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  try {
    await act(async () => root.render(<ImportPageDialog onImport={onImport} />))
    await openAndSubmit(host)
    await act(async () => root.unmount())
    expect(signal?.aborted).toBe(true)
  } finally {
    host.remove()
    vi.unstubAllGlobals()
  }
})
