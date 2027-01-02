import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type SiteReportSaid } from '../src/api.ts'
import { createServer } from '../src/server.ts'
import { BASE, TOKEN, stubFetch } from './fixtures.ts'

let client: Client | null = null

afterEach(async () => {
  await client?.close()
  client = null
})

async function ask(body: unknown, name: string, args: Record<string, unknown>, status = 200) {
  const { calls, fetchImpl } = stubFetch([{ status, body }])
  const server = createServer(new OpenOptimizeApi({ baseUrl: BASE, token: TOKEN }, fetchImpl))
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair()
  await server.connect(serverSide)
  client = new Client({ name: 'test', version: '0.0.0' })
  await client.connect(clientSide)
  const said = (await client.callTool({ name, arguments: args })) as CallToolResult
  return { url: calls[0]?.url, said, text: said.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n') }
}

const report: SiteReportSaid = {
  id: 'r1',
  title: 'November',
  site: 'Shop',
  home: 'https://example.com/',
  source: 'web',
  country: '',
  device: '',
  period: { start: '2026-11-03', end: '2026-11-30' },
  compared_with: { start: '2026-10-06', end: '2026-11-02' },
  fixed: true,
  kept_at: '2026-12-02T01:00:00Z',
  filtered: true,
  sections: [
    { kind: 'notes', heading: 'Notes', text: 'A good month.', answer: null },
    { kind: 'totals', heading: 'Headline metrics', text: '', answer: { now: { clicks: 1200, ctr: null }, before: null, absent: false, notes: ['12 Nov is missing.'] } },
    { kind: 'pages', heading: 'Top pages', text: '', answer: { rows: [{ name: 'https://example.com/a', title: 'A', now: { clicks: 9 }, before: { clicks: 4 } }], total: 30, notes: [] } },
    { kind: 'published', heading: 'What was published', text: '', answer: { rows: [{ title: 'New', address: 'https://example.com/new', day: '2026-11-09', updated: false }], total: 1, notes: [] } },
  ],
}

describe('reports and links', () => {
  it('reads a report with its notes first, and never gives an unknown figure as 0', async () => {
    const { url, text, said } = await ask(report, 'read_site_report', { id: 'r1' })
    expect(url).toBe(`${BASE}/api/v1/site-reports/r1`)
    expect(text).toContain('2026-11-03 to 2026-11-30, compared with 2026-10-06 to 2026-11-02')
    expect(text).toContain('ONLY SOME')
    expect(text).toContain('Snapshot: the data is as it was on 2026-12-02')
    expect(text).toContain('A good month.')
    expect(text).toContain('Note: 12 Nov is missing.\n1,200 clicks, CTR not known (before: not known)')
    expect(text).toContain('- A | https://example.com/a: 9 clicks (before: 4 clicks)\nThese are 1 of 30.')
    expect(text).toContain('- 2026-11-09: New (https://example.com/new)')
    expect(said.structuredContent).toEqual(report)
  })

  it('says so when there are no data for the dates', async () => {
    const { text } = await ask({ ...report, period: null, compared_with: null, sections: [] }, 'read_site_report', { id: 'r1' })
    expect(text).toContain('There is no data for its dates.')
  })

  it('lists reports, and says when there are none', async () => {
    const row = { id: 'r1', title: 'November', fixed: false, kept_at: null, updated: '2026-12-02T01:00:00Z' }
    const { url, text } = await ask([row], 'list_site_reports', { site_id: 's1' })
    expect(url).toBe(`${BASE}/api/v1/sites/s1/site-reports`)
    expect(text).toBe('- November [r1]: stays live')
    expect((await ask([], 'list_site_reports', { site_id: 's1' })).text).toContain('no reports')
  })

  it('lists links, open and ended', async () => {
    const link = { id: 'l1', name: 'Kim', report_id: null, has_password: true, open: true, created: '2026-12-01T00:00:00Z', ends: '2027-01-31T00:00:00Z', last_used: '2026-12-05T00:00:00Z' }
    const { url, text } = await ask([link, { ...link, name: '', report_id: 'r1', has_password: false, open: false, last_used: null }], 'list_shared_links', { site_id: 's1' })
    expect(url).toBe(`${BASE}/api/v1/sites/s1/links`)
    expect(text).toBe('- Kim: site data, open, with a password, ends 2027-01-31, last opened 2026-12-05\n- No name: a report [r1], ended, never opened')
  })

  it('passes on what the server refuses', async () => {
    const { said, text } = await ask({ detail: 'Report not found' }, 'read_site_report', { id: 'nope' }, 404)
    expect(said.isError).toBe(true)
    expect(text).toContain('Report not found')
  })
})
