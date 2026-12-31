import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type CrawledPage, type CrawlerRows, type Crawlers } from '../src/api.ts'
import { createServer } from '../src/server.ts'
import { BASE, TOKEN, stubFetch } from './fixtures.ts'

let client: Client | null = null

afterEach(async () => {
  await client?.close()
  client = null
})

async function connect(answers: { status?: number; body: unknown }[]) {
  const { calls, fetchImpl } = stubFetch(answers)
  const server = createServer(new OpenOptimizeApi({ baseUrl: BASE, token: TOKEN }, fetchImpl))
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair()
  await server.connect(serverSide)
  client = new Client({ name: 'test', version: '0.0.0' })
  await client.connect(clientSide)
  const call = async (name: string, args: Record<string, unknown>) => (await client!.callTool({ name, arguments: args })) as CallToolResult
  return { calls, call }
}

const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n')

const dated = { start: '2026-11-01', end: '2026-11-28', compared_with: null, missing: ['2026-11-05'], notes: ['Nothing came in on 1 of these days.'] }
const gptbot = { id: 'gptbot', name: 'GPTBot', kind: 'ai-training' }

const crawlers: Crawlers = {
  state: 'ready',
  first: '2026-10-01',
  newest: '2026-11-29',
  figures: {
    ...dated,
    compared_with: { start: '2026-10-04', end: '2026-10-31' },
    requests: { search: 0, 'ai-training': 1200 },
    previous: { search: 0, 'ai-training': 900 },
    over_time: [
      { start: '2026-11-04', end: '2026-11-04', requests: { search: 0 }, part: false },
      { start: '2026-11-05', end: '2026-11-05', requests: null, part: false },
    ],
    crawlers: [{ ...gptbot, maker: 'OpenAI', about: 'https://example.com/', requests: 1200, previous: 900, errors: 7, pages: 40, last: '2026-11-28T09:15:00Z', checks: { verified: 1200, failed: 3, unknown: 0 } }],
    statuses: [{ status: 200, requests: 1193, previous: 900, pages: 39 }],
    known: [gptbot],
  },
}

const rows: CrawlerRows = {
  ...dated,
  total_rows: 2,
  rows: [{ address: 'https://example.com/gutter-care-2', requests: 4, previous: null, crawlers: [gptbot], crawler_count: 3, last: '2026-11-28T09:15:00Z', status: 404, closest: { address: 'https://example.com/gutter-care', title: 'Gutter care' } }],
}

describe('Crawler tools', () => {
  it('get_crawlers passes the question on and puts the notes before the figures', async () => {
    const { calls, call } = await connect([{ body: crawlers }])
    const r = await call('get_crawlers', { site_id: 's1', kind: 'ai', compare: { start: '2026-10-04', end: '2026-10-31' } })
    expect(calls[0]?.method).toBe('GET')
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/crawlers?kind=ai&compare=2026-10-04_2026-10-31`)
    const said = text(r)
    expect(said.indexOf('Note: Nothing came in on 1')).toBeLessThan(said.indexOf('1,200'))
    expect(said).toContain('GPTBot [gptbot] (OpenAI, ai-training): 1,200 requests (before: 900), 40 pages, 7 errors; 1,200 verified, 3 someone else; last 2026-11-28 09:15 UTC')
    // Nothing came, and nothing is known, are said apart.
    expect(said).toContain('- 2026-11-04: none')
    expect(said).toContain('- 2026-11-05: not known')
    expect(r.structuredContent).toMatchObject({ state: 'ready' })
  })

  it('says when a site sends nothing here', async () => {
    const { call } = await connect([{ body: { state: 'none', first: null, newest: null, figures: null } }, { body: { state: 'waiting', first: null, newest: null, figures: null } }])
    expect(text(await call('get_crawlers', { site_id: 's1' }))).toContain('aren’t sent here yet')
    expect(text(await call('get_crawlers', { site_id: 's1' }))).toContain('nothing from a crawler has come in yet')
  })

  it('list_crawled_pages asks for the list it was told to', async () => {
    const { calls, call } = await connect([{ body: rows }, { body: { ...dated, total_rows: 0, rows: [], steps: { read: 1, asked: 2, never: 3 } } }])
    const said = text(await call('list_crawled_pages', { site_id: 's1', list: 'not-found', q: 'gutter care', offset: 0 }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/crawlers/not-found?q=gutter+care&offset=0&limit=50`)
    expect(said).toContain('- https://example.com/gutter-care-2: 4 requests, last answer 404, by GPTBot and 2 more, last asked for 2026-11-28 09:15 UTC, closest page https://example.com/gutter-care')
    expect(said).toContain('More: ask again with offset 1.')
    const ai = text(await call('list_crawled_pages', { site_id: 's1', list: 'ai', step: 'asked' }))
    expect(calls[1]?.url).toBe(`${BASE}/api/v1/sites/s1/crawlers/ai?step=asked&limit=50`)
    expect(ai).toContain('1 read, 2 asked for and not given, 3 not asked for')
    expect(ai).toContain('No rows.')
  })

  it('get_page_crawlers never says 0 for what isn’t known', async () => {
    const page: CrawledPage = { ...dated, address: 'https://example.com/a', requests: null, failed: null, last_ever: null, over_time: [], crawlers: [], latest: [] }
    const { calls, call } = await connect([{ body: page }])
    const said = text(await call('get_page_crawlers', { site_id: 's1', address: 'https://example.com/a?b=1&c' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/crawlers/page?address=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1%26c`)
    expect(said).toContain('Requests: not known. This log has no request for it by a crawler.')
  })

  it('refuses a field it doesn’t know, and gives the server’s own words for one a list can’t use', async () => {
    const { calls, call } = await connect([{ status: 400, body: { detail: 'There is no `status` to ask with here.' } }])
    expect((await call('get_crawlers', { site_id: 's1', crawlr: 'gptbot' })).isError).toBe(true)
    expect(calls).toHaveLength(0)
    const r = await call('list_crawled_pages', { site_id: 's1', list: 'ai', status: '404' })
    expect(r.isError).toBe(true)
    expect(text(r)).toContain('There is no `status` to ask with here.')
  })
})
