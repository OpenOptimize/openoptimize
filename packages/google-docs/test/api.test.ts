import { afterEach, describe, expect, it, vi } from 'vitest'
import { AddonApiError, fetchSharedBrief, syncSharedDraft } from '../src/api'
import { parseShareLink } from '../src/share-link'

const link = parseShareLink('https://briefs.example.com/s/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN')!

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('add-on API client', () => {
  it('fetches a shared brief without credentials', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ keyword: 'sourdough', status: 'ready', target: 80 }), { status: 200 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await fetchSharedBrief(link)
    expect(result.keyword).toBe('sourdough')
    expect(fetchMock).toHaveBeenCalledWith(
      'https://briefs.example.com/api/shared/qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN',
      { method: 'GET', credentials: 'omit' },
    )
  })

  it('maps 404 and network failures to clear messages', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 404 })))
    await expect(fetchSharedBrief(link)).rejects.toMatchObject({ status: 404 })

    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(fetchSharedBrief(link)).rejects.toThrow(/Could not reach briefs\.example\.com/)
  })

  const noMeta = { title: '', description: '' }

  it('distinguishes 409 conflict and 403 view-only errors when syncing', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 409 })))
    await expect(
      syncSharedDraft(link, { type: 'doc', content: [{ type: 'paragraph' }] }, 2, noMeta),
    ).rejects.toBeInstanceOf(AddonApiError)

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 409 })))
    await expect(
      syncSharedDraft(link, { type: 'doc', content: [{ type: 'paragraph' }] }, 2, noMeta),
    ).rejects.toMatchObject({ status: 409 })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 403 })))
    await expect(
      syncSharedDraft(link, { type: 'doc', content: [{ type: 'paragraph' }] }, 2, noMeta),
    ).rejects.toMatchObject({ status: 403 })
  })
})
