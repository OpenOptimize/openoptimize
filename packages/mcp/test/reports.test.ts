import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type ReportAnswer, type ReportSummary } from '../src/api.ts'
import { formatReport } from '../src/reports.ts'
import { createServer } from '../src/server.ts'
import { BASE, TOKEN, stubFetch } from './fixtures.ts'

let client: Client | null = null

afterEach(async () => {
  await client?.close()
  client = null
})

async function connect(body: unknown, status = 200) {
  const { calls, fetchImpl } = stubFetch([{ status, body }])
  const server = createServer(new OpenOptimizeApi({ baseUrl: BASE, token: TOKEN }, fetchImpl))
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair()
  await server.connect(serverSide)
  client = new Client({ name: 'test', version: '0.0.0' })
  await client.connect(clientSide)
  const call = async (name: string, args: Record<string, unknown>) => (await client!.callTool({ name, arguments: args })) as CallToolResult
  return { calls, call }
}

const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n')

const answer: ReportAnswer = {
  report: 'low-ctr',
  title: 'Low CTR for its position',
  settings: { share: 50 },
  start: '2026-11-01',
  end: '2026-11-28',
  compared_with: null,
  over: '',
  headline: { value: 1200, label: 'clicks a month', sentence: 'From 3 searches.' },
  columns: [
    { key: 'ctr', label: 'CTR', kind: 'percent', help: '' },
    { key: 'position', label: 'Position', kind: 'position', help: 'On average' },
    { key: 'moved', label: 'Change', kind: 'change', help: '' },
  ],
  rows_are: 'query',
  total_rows: 3,
  sort: 'ctr',
  descending: false,
  rows: [{ name: 'dog grooming', page: 'https://example.com/a', values: { ctr: 0.012, position: null, moved: 1.5 }, why: 'It gets 1.2% at position 4.', led: null }],
  how: ['Against your own searches.'],
  notes: ['A search feature we can’t see could be why.'],
  chart: null,
}

describe('Search reports', () => {
  it('list_reports gives each report with what its settings take', async () => {
    const reports: ReportSummary[] = [
      {
        key: 'losing-clicks',
        title: 'Pages losing clicks',
        about: 'Pages well down on their own best month',
        dates: false,
        chart: false,
        settings: [
          { name: 'percent', label: 'Down by at least %', kind: 'number', default: 20, least: 1, most: 100, whole: false, options: [], help: '' },
          { name: 'seasonal', label: 'Seasonal dips', kind: 'choice', default: 'out', least: null, most: null, whole: null, options: [{ value: 'out', label: 'Leave out' }, { value: 'in', label: 'Show' }], help: 'Each year.' },
        ],
      },
    ]
    const { calls, call } = await connect(reports)
    const said = text(await call('list_reports', { site_id: 's1' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/reports`)
    expect(said).toContain('[losing-clicks]: Pages well down on their own best month. Takes no dates.')
    expect(said).toContain('percent: Down by at least %. 1 to 100. Default 20.')
    expect(said).toContain('out (Leave out), in (Show). Default out. Each year.')
  })

  it('run_report puts what is left out before the figures, and unknown is not 0', async () => {
    const { calls, call } = await connect(answer)
    const r = await call('run_report', { site_id: 's1', report: 'low-ctr', settings: { share: 40 }, start: '2026-11-01' })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/reports/low-ctr`)
    expect(calls[0]?.body).toEqual({ settings: { share: 40 }, start: '2026-11-01', limit: 25 })
    const said = text(r)
    expect(said).toContain('Low CTR for its position (2026-11-01 to 2026-11-28): 1,200 clicks a month. From 3 searches.')
    expect(said.indexOf('Note: A search feature')).toBeLessThan(said.indexOf('dog grooming'))
    expect(said).toContain('- dog grooming | https://example.com/a: CTR 1.2%, Position unknown, Change +1.5. It gets 1.2% at position 4.')
    expect(said).toContain('More: ask again with offset 1.')
    expect(r.structuredContent).toMatchObject({ report: 'low-ctr', total_rows: 3 })
  })

  it('says what a chart shows, and which days are missing', () => {
    const days = formatReport({ ...answer, start: null, end: null, over: 'Last 13 weeks', chart: { kind: 'days', title: 'Clicks', start: '2026-02-28', values: [4, null, 0] } })
    expect(days).toContain('(Last 13 weeks)')
    expect(days).toContain('- 2026-02-28: 4\n- 2026-03-01: missing\n- 2026-03-02: 0')
    const steps = formatReport({ ...answer, rows: [], total_rows: 0, chart: { kind: 'stack', title: 'Searches', parts: ['1 to 3', '4 to 10'], steps: [{ start: '2026-11-01', end: '2026-11-28', values: [5, 1200], part: true }, { start: '2026-11-29', end: '2026-12-26', values: null, part: true }] } })
    expect(steps).toContain('Searches, by 1 to 3 | 4 to 10:\n- 2026-11-01 to 2026-11-28: 5 | 1,200 (some days missing)\n- 2026-11-29 to 2026-12-26: too many days missing')
    expect(steps).toContain('Nothing is in this report.')
  })

  it('refuses a field it doesn’t know, and passes on what the server refuses', async () => {
    const { calls, call } = await connect({ detail: 'There is no such report.' }, 404)
    expect((await call('run_report', { site_id: 's1', report: 'x', dates: '7' })).isError).toBe(true)
    expect(calls).toHaveLength(0)
    expect(text(await call('run_report', { site_id: 's1', report: 'x' }))).toContain('There is no such report. (HTTP 404)')
  })
})
