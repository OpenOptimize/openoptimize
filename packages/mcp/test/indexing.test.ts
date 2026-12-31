import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { type IndexedPage, OpenOptimizeApi, type VitalsPage, type VitalsStanding } from '../src/api.ts'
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

const page: IndexedPage = {
  id: 'p1', address: 'https://example.com/a', title: 'A', status: 'not-indexed', reason: 'Crawled - currently not indexed', clicks: 1200, crawled: '2026-12-01T02:00:00Z', checked: '2026-12-30T02:00:00Z', tried: '2026-12-30T02:00:00Z', error: '',
  changed: null, google_address: '', own_address: '', dropped: '2026-12-12T00:00:00Z', needs: ['dropped'],
}
const measured: VitalsPage['phone'] = { state: 'passes', lcp: 1800, inp: null, cls: 0.02, ratings: { lcp: 'good', inp: '', cls: 'good' }, first_day: '2026-11-29', last_day: '2026-12-26', checked: null, measured: '', history: [] }
const nothing: VitalsPage['phone'] = { ...measured, state: 'none', lcp: null, cls: null, ratings: { lcp: '', inp: '', cls: '' }, last_day: null }
const counts = { passes: 3, fails: 1, unsure: 0, none: 6, unknown: 0 }

describe('Indexing tools', () => {
  it('get_indexing gives the counts, then what they leave out', async () => {
    const { calls, call } = await connect([
      {
        body: {
          checking: true, pages: 10, indexed: 6, not_indexed: 3, unknown: 1, round_days: 1,
          reasons: [{ reason: 'Page with redirect', indexed: false, pages: 3, meaning: 'It leads to another.' }],
          needs: [{ need: 'dropped', pages: 2, least: false }, { need: 'stale', pages: 0, least: false }, { need: 'sitemap-out', pages: null, least: false }],
          days: [], notes: ['1 page hasn’t been checked.'],
        },
      },
    ])
    const r = await call('get_indexing', { site_id: 's 1' })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s%201/indexing`)
    expect(text(r).split('\n').slice(0, 2)).toEqual(['10 pages: 6 indexed, 3 not indexed, 1 not known.', 'Note: 1 page hasn’t been checked.'])
    expect(text(r)).toContain('- dropped (dropped out of the index): 2')
    expect(text(r)).toContain('- sitemap-out (in the sitemap but not indexed): not known')
    expect(text(r)).not.toContain('stale')
  })

  it('list_indexing_pages sends the filters and says how to get the rest', async () => {
    const { calls, call } = await connect([{ body: { total_rows: 3, rows: [page, { ...page, status: 'unknown', reason: '', clicks: null, crawled: null, needs: [] }], notes: [] } }])
    const r = await call('list_indexing_pages', { site_id: 's1', need: 'dropped', status: 'not-indexed' })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/indexing/pages?status=not-indexed&need=dropped&limit=50`)
    expect(text(r)).toContain('https://example.com/a: not indexed (Crawled - currently not indexed), 1,200 clicks, last crawled 2026-12-01. Needs attention: dropped')
    expect(text(r)).toContain('https://example.com/a: not known\n')
    expect(text(r)).toContain('More: ask again with offset 2.')
  })

  it('get_page_indexing asks by address and gives the history', async () => {
    const { calls, call } = await connect([
      {
        body: {
          ...page, meaning: 'Google read it.', robots: 'ALLOWED', indexing: '', fetch: '', crawled_as: '', sitemaps: [], linked_from: [], link: 'https://search.google.com/x', notes: [],
          rich: [{ type: 'FAQ', items: 1, issues: [{ message: 'Missing name', error: true }] }],
          history: [{ seen: '2026-12-12T00:00:00Z', address: '', status: 'not-indexed', reason: 'Crawled - currently not indexed', google_address: '', own_address: '', robots: '', indexing: '', fetch: '', rich: '' }],
        },
      },
    ])
    const r = await call('get_page_indexing', { site_id: 's1', address: 'https://example.com/a?b=1&c=2' })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/indexing/page?address=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1%26c%3D2`)
    expect(text(r)).toContain('- 2026-12-12: not-indexed (Crawled - currently not indexed)')
    expect(text(r)).toContain('Rich result: FAQ, 1; error: Missing name')
  })

  it('get_sitemaps never gives 0 for one that was not read', async () => {
    const map = { id: 'm1', address: 'https://example.com/a.xml', within: null, index: false, submitted: null, downloaded: null, warnings: 0, errors: 2, google_pages: null, read: null, error: 'robots.txt asks not to read it.', holds: null, away: null, indexed: null, not_indexed: null, unknown: null }
    const { call } = await connect([{ body: { checked: null, sitemaps: [map], notes: [] } }])
    expect(text(await call('get_sitemaps', { site_id: 's1' }))).toBe('- https://example.com/a.xml [m1]: what it holds is not known. Google: 2 errors, 0 warnings, last read never. The last time it couldn’t be read here: robots.txt asks not to read it.')
  })

  it('get_sitemaps only says there are none once Google has answered', async () => {
    const { call } = await connect([{ body: { checked: null, sitemaps: [], notes: [] } }, { body: { checked: '2026-12-30T02:00:00Z', sitemaps: [], notes: [] } }])
    expect(text(await call('get_sitemaps', { site_id: 's1' }))).toBe('No sitemaps are known yet.')
    expect(text(await call('get_sitemaps', { site_id: 's1' }))).toBe('Search Console lists no sitemaps for this site.')
  })

  it('get_core_web_vitals keeps no data apart, and reads one page when given its address', async () => {
    const standing: VitalsStanding = { checking: true, origin: 'https://example.com', pages: 10, phone: { ...measured, pages: counts, clicks: counts }, desktop: { ...nothing, pages: counts, clicks: null }, notes: ['A note.'] }
    const { calls, call } = await connect([{ body: standing }, { body: { id: 'p1', address: 'https://example.com/a', title: 'A', clicks: 5, phone: nothing, desktop: measured, notes: [] } }])
    const r = await call('get_core_web_vitals', { site_id: 's1' })
    expect(text(r)).toContain('Phones, all of https://example.com, 28 days to 2026-12-26: passes; LCP 1,800 ms (good), INP none, CLS 0.02 (good)')
    expect(text(r)).toContain('- no data (not known, neither fast nor slow): 6 pages, 6 clicks')
    expect(text(r)).toContain('Desktops, all of https://example.com: no data')
    const one = await call('get_core_web_vitals', { site_id: 's1', address: 'https://example.com/a' })
    expect(calls[1]?.url).toBe(`${BASE}/api/v1/sites/s1/web-vitals/page?address=https%3A%2F%2Fexample.com%2Fa`)
    expect(text(one)).toContain('Phones: no data')
  })

  it('list_core_web_vitals lists the pages, and a misspelled field is refused', async () => {
    const { calls, call } = await connect([{ body: { device: 'phone', total_rows: 0, rows: [], notes: [] } }])
    expect(text(await call('list_core_web_vitals', { site_id: 's1', state: 'fails', sort: 'lcp' }))).toBe('No pages match.')
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/web-vitals/pages?state=fails&sort=lcp&limit=50`)
    const refused = await call('list_core_web_vitals', { site_id: 's1', stat: 'fails' })
    expect(refused.isError).toBe(true)
    expect(calls).toHaveLength(1)
  })
})
