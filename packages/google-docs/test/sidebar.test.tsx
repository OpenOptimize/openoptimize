// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { brief as fixtureBrief } from '../../scorer/test/fixture'
import { App } from '../src/App'
import { NO_ARTICLE_TAB } from '../src/host'
import { blocksFromDoc, score, type Brief } from '@openoptimize/scorer'
import { snapshotToDoc } from '../src/convert'
import type { DocSnapshot, HostBridge, SharedBriefResponse, TiptapNode } from '../src/types'

const TOKEN = 'qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN'
const SHARE_URL = `https://briefs.example.com/s/${TOKEN}`

const richBrief: Brief = {
  ...fixtureBrief,
  questions: ['How long does a sourdough starter take?'],
  competitors: fixtureBrief.competitors.map((c, i) =>
    i === 0 ? { ...c, headings: [{ level: 2, text: 'Choosing flour' }], score: 75 } : c,
  ),
}

function makeSnapshot(imageCount = 2, bodyText = 'Start your sourdough starter with flour.'): DocSnapshot {
  return {
    docId: 'doc-1',
    title: 'How to make sourdough starter',
    imageCount,
    elements: [
      { kind: 'paragraph', heading: 1, runs: [{ text: 'How to make sourdough starter' }] },
      { kind: 'paragraph', heading: 0, runs: [{ text: bodyText }], images: imageCount },
      { kind: 'paragraph', heading: 2, runs: [{ text: 'Feeding your sourdough starter' }] },
      { kind: 'paragraph', heading: 2, runs: [{ text: 'Daily feeding schedule' }] },
    ],
  }
}

function makeResponse(
  canEdit = true,
  revision = 1,
  draftText = 'Initial draft',
): SharedBriefResponse {
  return {
    keyword: richBrief.keyword,
    country: 'AU',
    status: 'ready',
    target: 80,
    can_edit: canEdit,
    label: 'Writer',
    data: richBrief,
    draft: {
      doc: {
        type: 'doc',
        content: [{ type: 'paragraph', content: [{ type: 'text', text: draftText }] }],
      },
      revision,
      score: 10,
      words: 12,
      scorer: '0.1.0',
      updated: '2026-12-16T00:00:00Z',
    },
    max_upload_bytes: 10_000_000,
  }
}

// Most tests start from a Doc that has synced with this link before. `firstConnection` starts
// from one that never has, so nothing is acknowledged until its first save.
function makeHost(savedUrl: string | null = null, { firstConnection = false } = {}): HostBridge {
  let storedUrl = savedUrl
  const revisions = new Map<string, number>()
  return {
    isAppsScript: true,
    readDocument: vi.fn().mockResolvedValue(makeSnapshot(2)),
    insertHeading: vi.fn().mockResolvedValue(undefined),
    getLinkedBriefUrl: vi.fn().mockImplementation(async () => storedUrl),
    setLinkedBriefUrl: vi.fn().mockImplementation(async (url: string) => {
      storedUrl = url
    }),
    clearLinkedBriefUrl: vi.fn().mockImplementation(async () => {
      storedUrl = null
    }),
    rememberDraftRevision: async (docId, url, revision, afterSave) => {
      const key = `${docId}:${url}`
      const stored = revisions.get(key) ?? (firstConnection ? undefined : revision)
      if (afterSave && (stored === undefined || revision > stored)) {
        revisions.set(key, revision)
        return revision
      }
      if (stored !== undefined) revisions.set(key, stored)
      return stored ?? null
    },
  }
}

async function flush() {
  await act(async () => {
    await Promise.resolve()
    await Promise.resolve()
  })
}

const mountedRoots = new Set<Root>()

async function mountSidebar(host = makeHost(SHARE_URL)) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)
  mountedRoots.add(root)
  await act(async () => root.render(<App host={host} />))
  return {
    container,
    unmount() {
      act(() => root.unmount())
      mountedRoots.delete(root)
    },
  }
}

function button(container: HTMLElement, label: string): HTMLButtonElement {
  const found = Array.from(container.querySelectorAll('button')).find(
    (b) => b.textContent === label || b.getAttribute('aria-label') === label,
  )
  expect(found, label).toBeDefined()
  return found!
}

async function click(container: HTMLElement, label: string) {
  await act(async () => button(container, label).click())
}

function liveScore(container: HTMLElement) {
  return container.querySelector('[aria-label^="Score "][aria-label$=" of 100"]')?.textContent
}

function serverBrief(response = makeResponse()) {
  return Response.json(response)
}

function savedDraft(revision: number) {
  return Response.json({ ...makeResponse().draft, revision })
}

function deferredResponse() {
  let resolve!: (response: Response) => void
  const promise = new Promise<Response>((finish) => {
    resolve = finish
  })
  return { promise, resolve }
}

afterEach(() => {
  for (const root of mountedRoots) act(() => root.unmount())
  mountedRoots.clear()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('Google Docs sidebar', () => {
  it('connects via a share link, scores locally, inserts headings and handles sync + 409 conflicts', async () => {
    let putCount = 0
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method === 'PUT') {
        putCount += 1
        if (putCount === 1) {
          return new Response('', { status: 409 })
        }
        return new Response(
          JSON.stringify({
            revision: 3,
            score: 64,
            words: 17,
            scorer: '0.1.0',
            updated: '2026-12-16T01:00:00Z',
          }),
          { status: 200 },
        )
      }
      if (url.endsWith(`/api/shared/${TOKEN}`)) {
        return new Response(JSON.stringify(makeResponse(true, 2)), { status: 200 })
      }
      return new Response('', { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(null)
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    const input = container.querySelector('input[type="url"]') as HTMLInputElement
    expect(input).not.toBeNull()

    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(input, SHARE_URL)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => {
      container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    await flush()

    expect(host.setLinkedBriefUrl).toHaveBeenCalledWith(SHARE_URL)
    expect(container.textContent).toContain('how to make sourdough starter')
    expect(container.textContent).toContain('of 100')

    // Filter to To do terms, then drill into a term's evidence.
    const todoButton = Array.from(container.querySelectorAll('button')).find((b) => b.textContent === 'To do')!
    await act(async () => {
      todoButton.click()
    })
    const flourChip = Array.from(container.querySelectorAll<HTMLButtonElement>('button.oo-tag')).find((b) =>
      b.textContent?.includes('flour'),
    )!
    expect(flourChip).toBeDefined()
    await act(async () => {
      flourChip.click()
    })
    expect(container.textContent).toContain('Why this term')
    expect(container.textContent).toContain('Your Doc')

    await act(async () => {
      container.querySelector('button[aria-label="Back"]')?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    // Open Outline and insert a heading into the Google Doc.
    const outlineBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('Outline'),
    )!
    await act(async () => {
      outlineBtn.click()
    })
    const insertBtn = container.querySelector('button[aria-label^="Insert heading into Doc:"]') as HTMLButtonElement
    await act(async () => {
      insertBtn.click()
    })
    await flush()
    expect(host.insertHeading).toHaveBeenCalledWith(2, 'How long does a sourdough starter take?')

    await act(async () => {
      container.querySelector('button[aria-label="Back"]')?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    })

    // First sync triggers 409 conflict -> explicit Reload / Overwrite choices appear.
    const syncBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    )!
    await act(async () => {
      syncBtn.click()
    })
    await flush()
    expect(container.textContent).toContain('Reload brief')
    expect(container.textContent).toContain('Overwrite with this Doc')

    // Overwrite uses latest revision and succeeds, noting images remain in Google Docs.
    const overwriteBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Overwrite with this Doc',
    )!
    await act(async () => {
      overwriteBtn.click()
    })
    await flush()
    expect(container.textContent).toContain('Synced · Score 64 · 2 images stay in Google Docs')

    act(() => {
      root.unmount()
    })
  })

  it('shows view-only footer when the share link cannot edit', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify(makeResponse(false, 1)), { status: 200 })),
    )
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(SHARE_URL)
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    expect(container.textContent).toContain('View-only link — live score only')
    expect(container.textContent).not.toContain('Sync to OpenOptimize')

    act(() => {
      root.unmount()
    })
  })

  it('keeps a conflict open after Reload brief, shows the newer draft, and stops Sync from overwriting', async () => {
    let serverRevision = 1
    let serverText = 'Original draft'
    const putRevisions: number[] = []

    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as { revision: number; doc: unknown }
        putRevisions.push(body.revision)
        if (body.revision !== serverRevision) {
          return new Response('', { status: 409 })
        }
        serverRevision += 1
        serverText = JSON.stringify(body.doc)
        return new Response(
          JSON.stringify({
            revision: serverRevision,
            score: 70,
            words: 20,
            scorer: '0.1.0',
            updated: '2026-12-16T02:00:00Z',
          }),
          { status: 200 },
        )
      }
      if (url.endsWith(`/api/shared/${TOKEN}`)) {
        return new Response(JSON.stringify(makeResponse(true, serverRevision, serverText)), { status: 200 })
      }
      return new Response('', { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(SHARE_URL)
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    // Someone else edits and saves the draft in OpenOptimize while the writer works in Google Docs.
    serverRevision = 2
    serverText = 'Saved in the web editor by another writer'

    // Step 1: Sync is refused with 409.
    const syncBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    ) as HTMLButtonElement
    await act(async () => {
      syncBtn.click()
    })
    await flush()
    expect(putRevisions).toEqual([1])
    expect(container.textContent).toContain('Reload brief')
    expect(container.textContent).toContain('Overwrite with this Doc')

    // Step 2: Press Reload brief — must keep the conflict open and NOT advance the synced revision.
    const reloadBtn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent === 'Reload brief')!
    await act(async () => {
      reloadBtn.click()
    })
    await flush()

    expect(container.textContent).toContain('Overwrite with this Doc')
    const externalLink = container.querySelector(`a[href="${SHARE_URL}"]`)
    expect(externalLink).not.toBeNull()

    // The newer OpenOptimize draft can be viewed inside the sidebar.
    const viewDraftBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('View newer draft'),
    )!
    expect(viewDraftBtn).toBeDefined()
    await act(async () => {
      viewDraftBtn.click()
    })
    expect(container.textContent).toContain('Saved in the web editor by another writer')

    // Step 3: Attempting an ordinary Sync after Reload brief must NOT overwrite rev 2.
    const syncAfterReload = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    ) as HTMLButtonElement
    expect(syncAfterReload.disabled).toBe(true)
    await act(async () => {
      syncAfterReload.click()
    })
    await flush()
    expect(serverRevision).toBe(2)
    expect(serverText).toBe('Saved in the web editor by another writer')
    expect(putRevisions).toEqual([1])

    // Step 4: Only an explicit Overwrite with this Doc replaces rev 2 and clears the conflict.
    const overwriteBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Overwrite with this Doc',
    )!
    await act(async () => {
      overwriteBtn.click()
    })
    await flush()
    expect(putRevisions).toEqual([1, 2])
    expect(serverRevision).toBe(3)
    expect(container.textContent).toContain('Synced · Score 70')
    expect(container.textContent).not.toContain('Overwrite with this Doc')

    act(() => {
      root.unmount()
    })
  })

  it('does not let header Refresh brief silently overwrite a newer server revision', async () => {
    let serverRevision = 1
    let serverText = 'Original draft'
    const putRevisions: number[] = []

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
        if (init?.method === 'PUT') {
          const body = JSON.parse(String(init.body)) as { revision: number }
          putRevisions.push(body.revision)
          return new Response('', { status: body.revision === serverRevision ? 200 : 409 })
        }
        if (url.endsWith(`/api/shared/${TOKEN}`)) {
          return new Response(JSON.stringify(makeResponse(true, serverRevision, serverText)), { status: 200 })
        }
        return new Response('', { status: 404 })
      }),
    )
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(SHARE_URL)
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    serverRevision = 2
    serverText = 'Updated in web editor'

    const headerRefresh = container.querySelector('button[aria-label="Refresh brief and Doc"]') as HTMLButtonElement
    await act(async () => {
      headerRefresh.click()
    })
    await flush()

    const syncBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    ) as HTMLButtonElement
    expect(syncBtn.disabled).toBe(true)
    await act(async () => {
      syncBtn.click()
    })
    expect(putRevisions).toEqual([])
    expect(container.textContent).toContain('Overwrite with this Doc')

    act(() => {
      root.unmount()
    })
  })

  it('reads a fresh document before Sync and Overwrite so deleted text is never sent', async () => {
    let currentBody = 'Draft with SECRET-DELETE-ME-MARKER inside.'
    const putBodies: string[] = []
    let putCount = 0

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
        if (init?.method === 'PUT') {
          putCount += 1
          putBodies.push(String(init.body))
          if (putCount === 1) {
            return new Response('', { status: 409 })
          }
          return new Response(
            JSON.stringify({
              revision: 3,
              score: 65,
              words: 15,
              scorer: '0.1.0',
              updated: '2026-12-16T02:00:00Z',
            }),
            { status: 200 },
          )
        }
        if (url.endsWith(`/api/shared/${TOKEN}`)) {
          return new Response(JSON.stringify(makeResponse(true, putCount === 0 ? 1 : 2)), { status: 200 })
        }
        return new Response('', { status: 404 })
      }),
    )
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(SHARE_URL)
    host.readDocument = vi.fn().mockImplementation(async () => makeSnapshot(0, currentBody))

    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    // Writer deletes the marker and presses Sync immediately before the next 2.5 s poll.
    currentBody = 'Clean draft after deleting the marker.'
    const syncBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    )!
    await act(async () => {
      syncBtn.click()
    })
    await flush()

    expect(putBodies).toHaveLength(1)
    expect(putBodies[0]).not.toContain('SECRET-DELETE-ME-MARKER')
    expect(putBodies[0]).toContain('Clean draft after deleting the marker.')

    // Writer edits again before clicking Overwrite with this Doc.
    currentBody = 'Final reconciled text without old marker.'
    const overwriteBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Overwrite with this Doc',
    )!
    await act(async () => {
      overwriteBtn.click()
    })
    await flush()

    expect(putBodies).toHaveLength(2)
    expect(putBodies[1]).not.toContain('Clean draft after deleting the marker.')
    expect(putBodies[1]).toContain('Final reconciled text without old marker.')

    act(() => {
      root.unmount()
    })
  })

  it('refuses to save and reports an error if reading the Google Doc fails on Sync or Overwrite', async () => {
    const putCalls: string[] = []
    let failReads = false
    let conflictFirst = false

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
        if (init?.method === 'PUT') {
          putCalls.push(String(init.body))
          if (conflictFirst) {
            conflictFirst = false
            return new Response('', { status: 409 })
          }
          return new Response(
            JSON.stringify({
              revision: 2,
              score: 60,
              words: 14,
              scorer: '0.1.0',
              updated: '2026-12-16T02:00:00Z',
            }),
            { status: 200 },
          )
        }
        if (url.endsWith(`/api/shared/${TOKEN}`)) {
          return new Response(JSON.stringify(makeResponse(true, 1)), { status: 200 })
        }
        return new Response('', { status: 404 })
      }),
    )
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(SHARE_URL)
    host.readDocument = vi.fn().mockImplementation(async () => {
      if (failReads) throw new Error('Apps Script timeout')
      return makeSnapshot(0, 'Cached old text')
    })

    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    // Failing read on Sync must abort before PUT and show an error.
    failReads = true
    const syncBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    )!
    await act(async () => {
      syncBtn.click()
    })
    await flush()

    expect(putCalls).toHaveLength(0)
    expect(container.textContent).toContain('Could not read this Google Doc')
    expect(container.textContent).toContain('nothing was saved')

    // Now trigger a 409 conflict, then fail the read on Overwrite: must not PUT and must keep conflict open.
    failReads = false
    conflictFirst = true
    await act(async () => {
      syncBtn.click()
    })
    await flush()
    expect(putCalls).toHaveLength(1)
    expect(container.textContent).toContain('Overwrite with this Doc')

    failReads = true
    const overwriteBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Overwrite with this Doc',
    )!
    await act(async () => {
      overwriteBtn.click()
    })
    await flush()

    expect(putCalls).toHaveLength(1)
    expect(container.textContent).toContain('Could not read this Google Doc')
    expect(container.textContent).toContain('Overwrite with this Doc')

    act(() => {
      root.unmount()
    })
  })

  it('does not blindly overwrite if OpenOptimize advances again before Overwrite is pressed', async () => {
    let serverRevision = 1
    let serverText = 'Rev 1 draft'
    const putRevisions: number[] = []

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
        if (init?.method === 'PUT') {
          const body = JSON.parse(String(init.body)) as { revision: number }
          putRevisions.push(body.revision)
          if (body.revision !== serverRevision) {
            return new Response('', { status: 409 })
          }
          serverRevision += 1
          return new Response(
            JSON.stringify({
              revision: serverRevision,
              score: 72,
              words: 18,
              scorer: '0.1.0',
              updated: '2026-12-16T03:00:00Z',
            }),
            { status: 200 },
          )
        }
        if (url.endsWith(`/api/shared/${TOKEN}`)) {
          return new Response(JSON.stringify(makeResponse(true, serverRevision, serverText)), { status: 200 })
        }
        return new Response('', { status: 404 })
      }),
    )
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

    const host = makeHost(SHARE_URL)
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(<App host={host} />)
    })
    await flush()

    // Server moves to rev 2; Sync hits 409 and fetches rev 2.
    serverRevision = 2
    serverText = 'Rev 2 in web editor'
    const syncBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Sync to OpenOptimize',
    )!
    await act(async () => {
      syncBtn.click()
    })
    await flush()

    // While the writer is deciding, someone else saves rev 3.
    serverRevision = 3
    serverText = 'Rev 3 unseen edit'
    const overwriteBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Overwrite with this Doc',
    )!
    await act(async () => {
      overwriteBtn.click()
    })
    await flush()

    // Overwrite sent rev 2 (what the writer saw), got 409, and loaded rev 3 instead of clobbering it.
    expect(putRevisions).toEqual([1, 2])
    expect(serverRevision).toBe(3)
    expect(container.textContent).toContain('Overwrite with this Doc')

    const viewDraftBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('View newer draft'),
    )!
    await act(async () => {
      viewDraftBtn.click()
    })
    expect(container.textContent).toContain('Rev 3 unseen edit')

    act(() => {
      root.unmount()
    })
  })
})

describe('Google Docs sidebar request ordering', () => {
  it('keeps Sync blocked after Check again on a rebuilding brief with a conflict', async () => {
    let shared = makeResponse()
    const put = vi.fn(async () => new Response('', { status: 409 }))
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) =>
      init?.method === 'PUT' ? put() : serverBrief(shared),
    )
    const { container } = await mountSidebar()

    shared = makeResponse(true, 2)
    await click(container, 'Sync to OpenOptimize')
    shared = { ...shared, status: 'building', data: null }
    await click(container, 'Reload brief')

    shared = makeResponse(true, 2)
    await click(container, 'Check again')
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(true)
    await click(container, 'Sync to OpenOptimize')
    expect(put).toHaveBeenCalledTimes(1)
  })

  it('restores the acknowledged revision on reopen and remembers a successful Overwrite', async () => {
    let revision = 1
    const putRevisions: number[] = []
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method !== 'PUT') return serverBrief(makeResponse(true, revision))
      const body = JSON.parse(String(init.body)) as { revision: number }
      putRevisions.push(body.revision)
      return body.revision === revision ? savedDraft(++revision) : new Response('', { status: 409 })
    })
    const host = makeHost(SHARE_URL)
    const first = await mountSidebar(host)

    revision = 2
    await click(first.container, 'Sync to OpenOptimize')
    first.unmount()

    const reopened = await mountSidebar(host)
    expect(button(reopened.container, 'Sync to OpenOptimize').disabled).toBe(true)
    await click(reopened.container, 'Sync to OpenOptimize')
    expect(putRevisions).toEqual([1])
    await click(reopened.container, 'Overwrite with this Doc')
    expect(putRevisions).toEqual([1, 2])
    reopened.unmount()

    const { container } = await mountSidebar(host)
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(false)
    await click(container, 'Sync to OpenOptimize')
    expect(putRevisions).toEqual([1, 2, 3])
  })

  it('ignores a late Overwrite response after switching to a different brief', async () => {
    const otherToken = 'token-for-another-brief'
    const otherUrl = `https://briefs.example.com/s/${otherToken}`
    let revisionA = 1
    let revisionB = 2
    const overwriteA = deferredResponse()
    const put = vi.fn((url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body)) as { revision: number }
      if (url.includes(otherToken) || body.revision !== revisionA) {
        return new Response('', { status: 409 })
      }
      return overwriteA.promise
    })
    vi.stubGlobal('fetch', (url: string, init: RequestInit) =>
      init.method === 'PUT' ? put(url, init) : serverBrief(makeResponse(true, url.includes(otherToken) ? revisionB : revisionA)),
    )
    const { container } = await mountSidebar()

    revisionA = 2
    await click(container, 'Sync to OpenOptimize')
    await click(container, 'Overwrite with this Doc')
    await click(container, 'Change share link')

    await act(async () => {
      const input = container.querySelector('input[type="url"]')!
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, otherUrl)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await click(container, 'Connect brief')
    revisionB = 3
    await click(container, 'Sync to OpenOptimize')
    expect(container.textContent).toContain('OpenOptimize has a newer draft')

    await act(async () => overwriteA.resolve(savedDraft(3)))
    expect(container.textContent).toContain('OpenOptimize has a newer draft')
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(true)
    await click(container, 'Sync to OpenOptimize')
    expect(put).toHaveBeenCalledTimes(3)
  })

  it('keeps the save guard up until the conflict draft has loaded', async () => {
    const newerDraft = deferredResponse()
    const put = vi.fn(() => new Response('', { status: 409 }))
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method === 'PUT') return put()
      return put.mock.calls.length === 0 ? serverBrief() : newerDraft.promise
    })
    const { container } = await mountSidebar()

    await click(container, 'Sync to OpenOptimize')
    const sync = button(container, 'Syncing…')
    expect(sync.disabled).toBe(true)
    await act(async () => sync.click())
    expect(put).toHaveBeenCalledTimes(1)

    await act(async () => newerDraft.resolve(serverBrief(makeResponse(true, 2))))
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(true)
    expect(button(container, 'Overwrite with this Doc').disabled).toBe(false)
  })

  it('keeps Overwrite disabled when header Refresh fails during a save', async () => {
    const saving = deferredResponse()
    let failRefresh = false
    const put = vi.fn(() => put.mock.calls.length === 1 ? new Response('', { status: 409 }) : saving.promise)
    vi.stubGlobal('fetch', async (_url: string, init?: RequestInit) => {
      if (init?.method === 'PUT') return put()
      if (failRefresh) throw new Error('Refresh failed')
      return serverBrief(makeResponse(true, put.mock.calls.length === 0 ? 1 : 2))
    })
    const { container } = await mountSidebar()

    await click(container, 'Sync to OpenOptimize')
    await click(container, 'Overwrite with this Doc')
    failRefresh = true
    await click(container, 'Refresh brief and Doc')

    expect(button(container, 'Overwrite with this Doc').disabled).toBe(true)
    await click(container, 'Overwrite with this Doc')
    expect(put).toHaveBeenCalledTimes(2)

    await act(async () => saving.resolve(savedDraft(3)))
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(false)
  })

  it('keeps a conflict resolved when header Refresh returns after Overwrite', async () => {
    const saving = deferredResponse()
    const refreshing = deferredResponse()
    let revision = 1
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method === 'PUT') return revision === 2 ? new Response('', { status: 409 }) : saving.promise
      return revision === 3 ? refreshing.promise : serverBrief(makeResponse(true, revision))
    })
    const { container } = await mountSidebar()

    revision = 2
    await click(container, 'Sync to OpenOptimize')
    revision = 3
    await click(container, 'Overwrite with this Doc')
    await click(container, 'Refresh brief and Doc')

    await act(async () => saving.resolve(savedDraft(3)))
    await act(async () => refreshing.resolve(serverBrief(makeResponse(true, 3))))
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(false)
    expect(container.textContent).toContain('Synced')
    expect(container.textContent).not.toContain('OpenOptimize has a newer draft')
  })

  const edited = makeSnapshot(0, 'Water and flour feed a sourdough starter. Add water and flour after discarding the rest.')
  const editedScore = String(score(richBrief, blocksFromDoc(snapshotToDoc(edited, { includeImages: true }))).score)

  it('updates the live score when a document read takes longer than the poll interval', async () => {
    vi.useFakeTimers()
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    vi.stubGlobal('fetch', () => serverBrief())
    const host = makeHost(SHARE_URL)
    host.readDocument = vi.fn().mockResolvedValueOnce(makeSnapshot()).mockImplementation(
      () => new Promise<DocSnapshot>((resolve) => setTimeout(() => resolve(edited), 3000)),
    )
    const { container } = await mountSidebar(host)
    expect(liveScore(container)).not.toBe(editedScore)

    await act(async () => vi.advanceTimersByTimeAsync(5500))
    expect(liveScore(container)).toBe(editedScore)
  })

  it('keeps the latest live score when conflict recovery finishes after a document read', async () => {
    const newerDraft = deferredResponse()
    const put = vi.fn(() => new Response('', { status: 409 }))
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method === 'PUT') return put()
      return put.mock.calls.length === 0 ? serverBrief() : newerDraft.promise
    })
    const host = makeHost(SHARE_URL)
    host.readDocument = vi.fn().mockResolvedValue(makeSnapshot())
    const { container } = await mountSidebar(host)

    await click(container, 'Sync to OpenOptimize')
    vi.mocked(host.readDocument).mockResolvedValue(edited)
    await click(container, 'Re-read Google Doc')
    expect(liveScore(container)).toBe(editedScore)

    await act(async () => newerDraft.resolve(serverBrief(makeResponse(true, 2))))
    expect(liveScore(container)).toBe(editedScore)
  })
})

describe('Google Docs sidebar first connection', () => {
  function emptyDraft(revision: number): SharedBriefResponse {
    const response = makeResponse(true, revision)
    return { ...response, draft: { ...response.draft, doc: { type: 'doc', content: [{ type: 'paragraph' }] }, words: 0 } }
  }

  it('does not replace a web draft the Doc has never synced with', async () => {
    const putRevisions: number[] = []
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method !== 'PUT') return serverBrief(makeResponse(true, 4, 'Written in the web editor'))
      putRevisions.push((JSON.parse(String(init.body)) as { revision: number }).revision)
      return savedDraft(5)
    })
    const host = makeHost(SHARE_URL, { firstConnection: true })
    const first = await mountSidebar(host)

    expect(first.container.textContent).toContain('OpenOptimize already has a draft')
    expect(button(first.container, 'Sync to OpenOptimize').disabled).toBe(true)
    await click(first.container, 'Sync to OpenOptimize')
    expect(putRevisions).toEqual([])
    first.unmount()

    const reopened = await mountSidebar(host)
    expect(reopened.container.textContent).toContain('OpenOptimize already has a draft')
    await click(reopened.container, 'Overwrite with this Doc')
    expect(putRevisions).toEqual([4])
    expect(button(reopened.container, 'Sync to OpenOptimize').disabled).toBe(false)
  })

  it('connects straight away when the brief has no draft yet', async () => {
    const put = vi.fn(() => savedDraft(2))
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) =>
      init?.method === 'PUT' ? put() : serverBrief(emptyDraft(1)),
    )
    const { container } = await mountSidebar(makeHost(SHARE_URL, { firstConnection: true }))

    expect(container.textContent).not.toContain('OpenOptimize already has a draft')
    await click(container, 'Sync to OpenOptimize')
    expect(put).toHaveBeenCalledTimes(1)
    expect(container.textContent).toContain('Synced')
  })

  it('remembers a save that returns after the sidebar unmounted', async () => {
    let revision = 1
    const saving = deferredResponse()
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) =>
      init?.method === 'PUT' ? saving.promise : serverBrief(makeResponse(true, revision)),
    )
    const host = makeHost(SHARE_URL)
    const first = await mountSidebar(host)

    await click(first.container, 'Sync to OpenOptimize')
    first.unmount()
    revision = 2
    await act(async () => saving.resolve(savedDraft(2)))

    const { container } = await mountSidebar(host)
    expect(container.textContent).not.toContain('OpenOptimize has a newer draft')
    expect(button(container, 'Sync to OpenOptimize').disabled).toBe(false)
  })
})

describe('Google Docs sidebar SEO title and meta description', () => {
  // Shaped as builder 0.6 and later make briefs: the SEO title and description are checked.
  const metaBrief: Brief = {
    ...richBrief,
    checks: [
      ...richBrief.checks,
      { id: 'seo-title', kind: 'keyword_in_seo_title', weight: 6 },
      { id: 'seo-title-length', kind: 'seo_title_length', min: 40, max: 60, weight: 3 },
      { id: 'description', kind: 'keyword_in_description', weight: 3 },
      { id: 'description-length', kind: 'description_length', min: 120, max: 160, weight: 3 },
    ],
  }
  const title = 'How to make a sourdough starter in seven days'
  const description =
    'A sourdough starter needs flour, water and a week of daily feeds. Here is what to feed it, when, and how to tell it is ready.'

  function withMeta(data: Brief, meta = { seo_title: title, description }): SharedBriefResponse {
    const response = makeResponse()
    return { ...response, data, draft: { ...response.draft, ...meta } }
  }

  // makeSnapshot(2) as the web editor stores it, built by hand so the expected score does not share
  // the sidebar's own conversion.
  const editorDoc: TiptapNode = {
    type: 'doc',
    content: [
      { type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'How to make sourdough starter' }] },
      { type: 'paragraph', content: [{ type: 'text', text: 'Start your sourdough starter with flour.' }] },
      { type: 'image' },
      { type: 'image' },
      { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Feeding your sourdough starter' }] },
      { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Daily feeding schedule' }] },
    ],
  }

  function editorScore(data: Brief, meta: { title: string; description: string }) {
    return String(score(data, blocksFromDoc(editorDoc), meta).score)
  }

  async function type(container: HTMLElement, label: string, value: string) {
    const field = container.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[aria-label="${label}"]`)
    expect(field, label).not.toBeNull()
    const proto = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
    await act(async () => {
      Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(field, value)
      field!.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }

  it('scores the saved SEO title and description as the editor does', async () => {
    vi.stubGlobal('fetch', () => serverBrief(withMeta(metaBrief)))
    const { container } = await mountSidebar()

    const withFields = editorScore(metaBrief, { title, description })
    expect(withFields).not.toBe(editorScore(metaBrief, { title: '', description: '' }))
    expect(liveScore(container)).toBe(withFields)
  })

  it('scores and syncs a title and description written in the sidebar', async () => {
    const bodies: Array<{ seo_title?: string; description?: string }> = []
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method !== 'PUT') return serverBrief(withMeta(metaBrief, { seo_title: '', description: '' }))
      bodies.push(JSON.parse(String(init.body)) as { seo_title?: string; description?: string })
      return savedDraft(2)
    })
    const { container } = await mountSidebar()

    await click(container, 'SEO title and description')
    await type(container, 'SEO title', title)
    await type(container, 'Meta description', description)
    expect(container.textContent).toContain(`${title.length} of 40 to 60 characters`)
    await click(container, 'Back')
    expect(liveScore(container)).toBe(editorScore(metaBrief, { title, description }))

    await click(container, 'Sync to OpenOptimize')
    expect(bodies).toEqual([expect.objectContaining({ seo_title: title, description })])
  })

  it('keeps a newer web description when only the title was edited here', async () => {
    const editedTitle = 'Sourdough starter: a seven day guide for beginners'
    const webDescription = 'Written on the web after this Doc connected, and it must survive an Overwrite from the Doc.'
    let server = withMeta(metaBrief, { seo_title: title, description })
    const bodies: Array<{ seo_title?: string; description?: string }> = []
    let puts = 0
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method !== 'PUT') return serverBrief(server)
      puts += 1
      if (puts === 1) return Response.json({ detail: 'This draft changed.' }, { status: 409 })
      bodies.push(JSON.parse(String(init.body)) as { seo_title?: string; description?: string })
      return savedDraft(3)
    })
    const { container } = await mountSidebar()

    await click(container, 'SEO title and description')
    await type(container, 'SEO title', editedTitle)
    await click(container, 'Back')
    server = { ...server, draft: { ...server.draft, revision: 2, description: webDescription } }

    await click(container, 'Sync to OpenOptimize')
    expect(container.textContent).toContain('OpenOptimize has a newer draft')
    await click(container, 'View newer draft')
    expect(container.textContent).toContain(webDescription)
    await click(container, 'Back')

    await click(container, 'SEO title and description')
    const field = container.querySelector<HTMLTextAreaElement>('[aria-label="Meta description"]')
    expect(field?.value).toBe(webDescription)
    await click(container, 'Back')

    await click(container, 'Overwrite with this Doc')
    expect(bodies).toEqual([expect.objectContaining({ seo_title: editedTitle, description: webDescription })])
  })

  it('stops showing Synced once the title changes again', async () => {
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) =>
      init?.method === 'PUT' ? savedDraft(2) : serverBrief(withMeta(metaBrief)),
    )
    const { container } = await mountSidebar()

    await click(container, 'Sync to OpenOptimize')
    expect(container.textContent).toContain('Synced')
    await click(container, 'SEO title and description')
    await type(container, 'SEO title', `${title}!`)
    await click(container, 'Back')
    expect(container.textContent).not.toContain('Synced')
  })

  it('leaves the score of an older brief as it was', async () => {
    vi.stubGlobal('fetch', () => serverBrief(withMeta(richBrief)))
    const { container } = await mountSidebar()

    expect(liveScore(container)).toBe(editorScore(richBrief, { title: '', description: '' }))
    await click(container, 'SEO title and description')
    expect(container.textContent).toContain('A guide only')
  })
})

describe('Google Docs sidebar writer’s brief and tabs', () => {
  const writerBrief: TiptapNode = {
    type: 'doc',
    content: [
      { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Audience' }] },
      { type: 'paragraph', content: [{ type: 'text', text: 'Home bakers starting their first loaf.' }] },
      {
        type: 'bulletList',
        content: [
          {
            type: 'listItem',
            content: [
              {
                type: 'paragraph',
                content: [
                  { type: 'text', text: 'Link to ' },
                  { type: 'text', text: 'our flour guide', marks: [{ type: 'link', attrs: { href: 'https://example.com/flour' } }] },
                  { type: 'text', text: ' and ' },
                  { type: 'text', text: 'this', marks: [{ type: 'link', attrs: { href: 'javascript:alert(1)' } }] },
                ],
              },
            ],
          },
        ],
      },
    ],
  }

  it('shows the writer’s brief from OpenOptimize above the score, without scoring it', async () => {
    vi.stubGlobal('fetch', () => serverBrief({ ...makeResponse(), writer_brief: { doc: writerBrief, revision: 3 } }))
    const { container } = await mountSidebar()

    const section = container.querySelector('[aria-label="Writer’s brief"]')
    expect(section?.textContent).toContain('Home bakers starting their first loaf.')
    expect(section?.compareDocumentPosition(container.querySelector('[aria-label^="Score "]')!)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )
    const links = Array.from(section!.querySelectorAll('a'))
    expect(links.map((a) => a.getAttribute('href'))).toEqual(['https://example.com/flour'])
    expect(liveScore(container)).toBe(
      String(score(richBrief, blocksFromDoc(snapshotToDoc(makeSnapshot(2), { includeImages: true }))).score),
    )
  })

  it('never sends the writer’s brief with the draft', async () => {
    const bodies: string[] = []
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method !== 'PUT') return serverBrief({ ...makeResponse(), writer_brief: { doc: writerBrief, revision: 3 } })
      bodies.push(String(init.body))
      return savedDraft(2)
    })
    const { container } = await mountSidebar()

    await click(container, 'Sync to OpenOptimize')
    expect(bodies).toHaveLength(1)
    expect(bodies[0]).toContain('Start your sourdough starter with flour.')
    expect(bodies[0]).not.toContain('Home bakers')
  })

  it('shows nothing for an empty writer’s brief or an install without one', async () => {
    vi.stubGlobal('fetch', () =>
      serverBrief({ ...makeResponse(), writer_brief: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 } }),
    )
    const { container } = await mountSidebar()
    expect(container.querySelector('[aria-label="Writer’s brief"]')).toBeNull()
  })

  it('says which tab it scores when the Doc has several', async () => {
    vi.stubGlobal('fetch', () => serverBrief())
    const host = makeHost(SHARE_URL)
    host.readDocument = vi.fn().mockResolvedValue({ ...makeSnapshot(), articleTab: 'Article' })
    const { container } = await mountSidebar(host)
    expect(container.textContent).toContain('Scoring the “Article” tab')
  })

  it('drops the score when the article tab goes away after connecting', async () => {
    vi.stubGlobal('fetch', () => serverBrief())
    const host = makeHost(SHARE_URL)
    host.readDocument = vi
      .fn()
      .mockResolvedValueOnce({ ...makeSnapshot(), articleTab: 'Article' })
      .mockRejectedValue(new Error(NO_ARTICLE_TAB))
    const { container } = await mountSidebar(host)
    expect(liveScore(container)).toBeTruthy()

    await click(container, 'Re-read Google Doc')
    expect(container.textContent).toContain('Add a tab for the article.')
    expect(container.textContent).not.toContain('Scoring the “Article” tab')
    expect(liveScore(container)).toBeUndefined()
  })

  it('explains when the Doc has no tab to score besides the Brief', async () => {
    vi.stubGlobal('fetch', () => serverBrief())
    const host = makeHost(SHARE_URL)
    host.readDocument = vi.fn().mockRejectedValue(new Error('This Doc has no tab to score besides "Brief". Add a tab for the article.'))
    const { container } = await mountSidebar(host)
    expect(container.textContent).toContain('Add a tab for the article.')
  })

  it.each([
    ['custom', { coverage: 1, usage: 0, structure: 0 }],
    ['default', { coverage: 0.65, usage: 0.1, structure: 0.25 }],
  ])('shows saved and newer draft scores with %s weights and no Custom weights label', async (_name, weights) => {
    let serverRevision = 1
    const response = (revision: number) => ({ ...makeResponse(true, revision), data: { ...richBrief, weights } })
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
        if (init?.method === 'PUT') {
          const body = JSON.parse(String(init.body)) as { revision: number }
          if (body.revision !== serverRevision) return new Response('', { status: 409 })
          serverRevision += 1
          return Response.json({ ...makeResponse().draft, revision: serverRevision, score: 70, weights })
        }
        if (url.endsWith(`/api/shared/${TOKEN}`)) return Response.json(response(serverRevision))
        return new Response('', { status: 404 })
      }),
    )
    const { container } = await mountSidebar()
    await flush()
    // The workspace chose the split; a writer is not reminded of it beside every score (#274).
    const labelled = (el: Element | null | undefined) => /custom weights/i.test(el?.textContent ?? '') || el?.querySelector('[aria-label^="Custom weights"]') != null

    serverRevision = 2
    await click(container, 'Sync to OpenOptimize')
    await flush()
    const conflict = container.querySelector('[role="alert"]')
    expect(conflict?.textContent).toContain('Score 10')
    expect(labelled(conflict)).toBe(false)

    await act(async () => Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.includes('View newer draft'))!.click())
    const panel = Array.from(container.querySelectorAll('.ev')).find((el) => el.textContent?.includes('Newer draft in OpenOptimize'))
    expect(panel?.textContent).toContain('Score 10')
    expect(labelled(panel)).toBe(false)

    await click(container, 'Overwrite with this Doc')
    await flush()
    const synced = container.querySelector('[role="status"]')
    expect(synced?.textContent).toContain('Synced · Score 70')
    expect(labelled(synced)).toBe(false)
  })
})
