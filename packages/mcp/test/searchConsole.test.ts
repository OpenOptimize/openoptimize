import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type SearchAnswer, type SearchSources } from '../src/api.ts'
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

const counts = { clicks: 5, impressions: 1200, ctr: 0.0042, position: 8.4, previous: null, change: null }

const answer: SearchAnswer = {
  source: 'web',
  start: '2026-11-01',
  end: '2026-11-28',
  compared_with: null,
  final: true,
  counted: 'page',
  partial: true,
  days: { held: 28, missing: [], cut_short: [], last_final: '2026-11-28', still_changing: [] },
  whole: { ...counts, clicks: 90, impressions: 4000, counted: 'page', partial: false },
  matched: counts,
  total_rows: 3,
  rows: [{ ...counts, query: 'dog grooming', page: 'https://example.com/a' }],
  notes: ['Google leaves rare searches out.'],
}

describe('Search Console tools', () => {
  it('list_sites says which sites can be asked about', async () => {
    const { calls, call } = await connect([
      {
        body: [
          { id: 's1', name: 'Shop', home: 'https://example.com/', is_default: true, search_console: true },
          { id: 's2', name: 'Blog', home: 'https://example.org/', is_default: false, search_console: false },
        ],
      },
    ])
    const r = await call('list_sites', {})
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites`)
    expect(calls[0]?.headers.Authorization).toBe(`Bearer ${TOKEN}`)
    expect(text(r)).toContain('Shop [s1]: https://example.com/\n')
    expect(text(r)).toContain('Blog [s2]: https://example.org/ (no Search Console property)')
  })

  it('get_search_console_data lists the splits, and those held for fewer days', async () => {
    const data: SearchSources = {
      properties: [{ id: 'p1', site_url: 'sc-domain:example.com', status: 'done', imported_at: null, counts_as_site: true }],
      sources: [
        {
          source: 'web',
          name: 'Web search',
          first: '2025-08-01',
          last: '2026-11-28',
          days: 485,
          splits: [
            { dimensions: [], by_page: false, days: 485, first: '2025-08-01', last: '2026-11-28' },
            { dimensions: ['hour'], by_page: false, days: 8, first: '2026-11-21', last: '2026-11-28' },
          ],
        },
      ],
    }
    const { calls, call } = await connect([{ body: data }])
    const said = text(await call('get_search_console_data', { site_id: 's1' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/search-console`)
    expect(said).toContain('sc-domain:example.com [p1]: import done, covers exactly what the site does')
    expect(said).toContain('- totals (by property)')
    expect(said).toContain('- hour (by property, 8 days from 2026-11-21 to 2026-11-28)')
  })

  it('query_search_console passes the question on and puts the notes before the figures', async () => {
    const { calls, call } = await connect([{ body: answer }])
    const question = {
      dimensions: ['query', 'page'],
      start: '2026-11-01',
      end: '2026-11-28',
      filters: [{ dimension: 'country', values: ['aus'] }],
    }
    const r = await call('query_search_console', { site_id: 's1', ...question })
    expect(calls[0]?.method).toBe('POST')
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/search-console/query`)
    expect(calls[0]?.body).toEqual({ ...question, limit: 50 })
    const said = text(r)
    expect(said.indexOf('Note: Google leaves rare searches out.')).toBeLessThan(said.indexOf('90 clicks'))
    expect(said).toContain('Total for these days, counted by page: 90 clicks')
    expect(said).toContain('https://example.com/a | dog grooming: 5 clicks, 1,200 impressions, CTR 0.4%, position 8.4')
    expect(said).toContain('More: ask again with offset 1.')
    expect(r.structuredContent).toMatchObject({ partial: true, total_rows: 3 })
  })

  it('says when figures are not final, and when nothing matches', async () => {
    const { call } = await connect([{ body: { ...answer, final: false, matched: null, whole: null, rows: [], total_rows: 0 } }])
    const said = text(await call('query_search_console', { site_id: 's1', newest: true, dimensions: ['day'] }))
    expect(said).toContain('NOT FINAL')
    expect(said).toContain('Nothing matches.')
  })

  it('find_declining_pages asks for the pages that lost clicks, worst first', async () => {
    const change = { ...counts, previous: { clicks: 40, impressions: 1500, ctr: 0.0267, position: 5 }, change: { clicks: -35, impressions: -300, position: 3.4 } }
    const compared: SearchAnswer = { ...answer, compared_with: { start: '2026-10-04', end: '2026-10-31' }, total_rows: 1, rows: [{ ...change, page: 'https://example.com/a' }] }
    const { calls, call } = await connect([{ body: compared }, { body: compared }])
    const said = text(await call('find_declining_pages', { site_id: 's1' }))
    expect(calls[0]?.body).toEqual({
      dimensions: ['page'],
      compare: 'previous',
      limits: [{ metric: 'clicks_change', at_most: -1 }],
      sort: 'clicks_change',
      descending: false,
      limit: 25,
    })
    expect(said).toContain('change: clicks -35, impressions -300, position +3.4 (worse)')
    await call('find_declining_pages', { site_id: 's1', compare: 'last_year', min_clicks_lost: 10 })
    expect(calls[1]?.body).toMatchObject({ compare: 'last_year', limits: [{ metric: 'clicks_change', at_most: -10 }] })
  })

  it('find_search_opportunities asks for searches just short of the top', async () => {
    const { calls, call } = await connect([{ body: answer }])
    await call('find_search_opportunities', { site_id: 's1', min_impressions: 100 })
    expect(calls[0]?.body).toEqual({
      dimensions: ['query', 'page'],
      limits: [
        { metric: 'position', at_least: 4, at_most: 20 },
        { metric: 'impressions', at_least: 100 },
      ],
      sort: 'impressions',
      limit: 25,
    })
  })

  it('says when the total itself is short', async () => {
    const { call } = await connect([{ body: { ...answer, whole: { ...answer.whole, partial: true } } }])
    expect(text(await call('query_search_console', { site_id: 's1', dimensions: ['page'] }))).toContain('Total for these days (SHORT: see the notes)')
  })

  it('passes on what is wrong with a field', async () => {
    const detail = [{ type: 'less_than_equal', loc: ['body', 'payload', 'end'], msg: 'Input should be less than or equal to 2100-01-01' }]
    const { call } = await connect([{ status: 422, body: { detail } }])
    const r = await call('query_search_console', { site_id: 's1', end: '9999-12-31' })
    expect(text(r)).toContain('end: Input should be less than or equal to 2100-01-01')
  })

  it.each([
    ['list_sites', { site: 's1' }, 'site'],
    ['get_search_console_data', { site_id: 's1', source: 'web' }, 'source'],
    ['query_search_console', { site_id: 's1', filter: [{ dimension: 'page', values: ['/a'] }] }, 'filter'],
    ['query_search_console', { site_id: 's1', filters: [{ dimension: 'page', op: 'contains', values: ['/a'] }] }, 'op'],
    ['query_search_console', { site_id: 's1', dimensions: ['page'], limits: [{ metric: 'clicks', min: 5 }] }, 'min'],
    ['query_search_console', { site_id: 's1', compare: { start: '2026-10-01', end: '2026-10-28', until: '2026-10-29' } }, 'until'],
    ['find_declining_pages', { site_id: 's1', min_clicks: 5 }, 'min_clicks'],
    ['find_search_opportunities', { site_id: 's1', dimensions: ['page'] }, 'dimensions'],
    ['get_group_figures', { site_id: 's1', group: 'g1' }, 'group'],
    ['get_anonymized_queries', { site_id: 's1', by: 'page' }, 'by'],
  ])('%s refuses a field it does not know, by name (%j)', async (name, args, field) => {
    const { calls, call } = await connect([{ body: [] }])
    const r = await call(name, args)
    expect(r.isError).toBe(true)
    expect(text(r)).toContain(`Unrecognized key: "${field}"`)
    expect(calls).toHaveLength(0)
  })

  it('says beside a total alone that it is short', async () => {
    const total = { ...answer, whole: null, rows: [], total_rows: 0 }
    const { call } = await connect([{ body: total }, { body: { ...total, partial: false } }])
    expect(text(await call('query_search_console', { site_id: 's1' }))).toContain('Total (SHORT: see the notes): 5 clicks')
    expect(text(await call('query_search_console', { site_id: 's1' }))).toContain('Total: 5 clicks')
  })

  it('passes on why a question was refused', async () => {
    const { call } = await connect([{ status: 400, body: { detail: 'There is no split of Web search by hour, query.' } }])
    const r = await call('query_search_console', { site_id: 's1', dimensions: ['hour', 'query'] })
    expect(r.isError).toBe(true)
    expect(text(r)).toContain('There is no split of Web search by hour, query.')
  })

  const dated = { source: 'web', start: '2026-11-01', end: '2026-11-28', compared_with: null, notes: ['Never add groups up.'] }

  it('list_site_groups gives the IDs a question can use, and the question sends them on', async () => {
    const { calls, call } = await connect([
      { body: { groups: [{ id: 'g1', kind: 'page', name: 'Tools', priority: true, rules: [{ on: 'address', operator: 'starts_with', value: '/tools/' }], added: 2, removed: 0 }], notes: [] } },
      { body: answer },
    ])
    const said = text(await call('list_site_groups', { site_id: 's1' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/groups`)
    expect(said).toContain('Tools [g1]: page group, PRIORITY')
    expect(said).toContain('"/tools/"')
    expect(said).toContain('2 added by hand')
    const where = { any: [{ on: 'page_group', operator: 'is', value: 'g1' }, { all: [{ on: 'query_words', operator: 'at_least', value: 4 }] }] }
    await call('query_search_console', { site_id: 's1', where })
    expect(calls[1]?.body).toEqual({ where, limit: 50 })
  })

  it('get_group_figures says what is unknown and never gives it as none', async () => {
    const groups = [
      { id: 'g1', name: 'Tools', priority: false, count: 14, figures: counts, problem: '' },
      { id: 'g2', name: 'Broken', priority: false, count: null, figures: null, problem: 'That pattern can’t be read.' },
    ]
    const { calls, call } = await connect([{ body: { ...dated, kind: 'page', groups } }])
    const said = text(await call('get_group_figures', { site_id: 's1', compare: 'previous', device: 'mobile' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/groups/figures?compare=previous&device=mobile`)
    expect(said).toContain('Tools [g1] (14 pages): 5 clicks')
    expect(said).toContain('Broken [g2]: unknown. That pattern can’t be read.')
    expect(said.indexOf('Never add groups up')).toBeLessThan(said.indexOf('Tools'))
  })

  it('get_branded_searches gives both sides and what is on neither, or why not', async () => {
    const split = { ...dated, by: 'words', branded: counts, other: { ...counts, clicks: 7 }, neither: { clicks: 3, impressions: 40 }, why: '' }
    const { calls, call } = await connect([{ body: split }, { body: { ...split, branded: null, other: null, neither: null, why: 'Add brand words.' } }])
    const said = text(await call('get_branded_searches', { site_id: 's1' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/branded`)
    expect(said).toContain('Branded: 5 clicks')
    expect(said).toContain('Not branded: 7 clicks')
    expect(said).toContain('On neither side: 3 clicks')
    expect(text(await call('get_branded_searches', { site_id: 's1', by: 'google' }))).toContain('No split: Add brand words.')
  })

  it('get_anonymized_queries gives the share anonymized, or says it can’t be measured', async () => {
    const total = { clicks: 200, impressions: 1000, anonymized_clicks: 50, anonymized_impressions: 700 }
    const body = { ...dated, counted: 'property', total, previous: null, days_measured: 28, pages: [{ page: 'https://example.com/a', ...total }], pages_total: 9, why: '' }
    const { calls, call } = await connect([{ body }, { body: { ...body, total: null, pages: [], why: 'Not in yet.' } }])
    const said = text(await call('get_anonymized_queries', { site_id: 's1', of: 'impressions' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/anonymized-queries?of=impressions`)
    expect(said).toContain('50 of 200 clicks anonymized (25.0%)')
    expect(said).toContain('Pages with the most anonymized, 1 of 9')
    expect(text(await call('get_anonymized_queries', { site_id: 's1' }))).toContain('Can’t be measured: Not in yet.')
  })
})
