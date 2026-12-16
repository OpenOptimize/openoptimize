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

function makeSnapshot(imageCount = 2): DocSnapshot {
  return {
    docId: 'doc-1',
    title: 'How to make sourdough starter',
    imageCount,
    elements: [
      { kind: 'paragraph', heading: 1, runs: [{ text: 'How to make sourdough starter' }] },
      { kind: 'paragraph', heading: 0, runs: [{ text: 'Start your sourdough starter with flour.' }], images: imageCount },
      { kind: 'paragraph', heading: 2, runs: [{ text: 'Feeding your sourdough starter' }] },
      { kind: 'paragraph', heading: 2, runs: [{ text: 'Daily feeding schedule' }] },
    ],
  }
}

function makeResponse(canEdit = true, revision = 1): SharedBriefResponse {
  return {
    keyword: richBrief.keyword,
    country: 'AU',
    status: 'ready',
    target: 80,
    can_edit: canEdit,
    label: 'Writer',
    data: richBrief,
    draft: {
      doc: { type: 'doc', content: [{ type: 'paragraph' }] },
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
})
