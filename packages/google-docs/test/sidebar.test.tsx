// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { brief as fixtureBrief } from '../../scorer/test/fixture'
import { App } from '../src/App'
import type { Brief } from '@openoptimize/scorer'
import type { DocSnapshot, HostBridge, SharedBriefResponse } from '../src/types'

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

function makeHost(savedUrl: string | null = null): HostBridge {
  let storedUrl = savedUrl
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
  }
}

async function flush() {
  await act(async () => {
    await Promise.resolve()
    await Promise.resolve()
  })
}

afterEach(() => {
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
    await act(async () => {
      syncBtn.click()
    })
    await flush()

    expect(putRevisions).not.toContain(2)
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
