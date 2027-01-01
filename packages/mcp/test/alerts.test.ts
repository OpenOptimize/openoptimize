import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type AlertDetail, type AlertList, type AlertSummary } from '../src/api.ts'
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

const alert: AlertSummary = {
  id: 'a1',
  site: 's1',
  site_name: 'Shop',
  check: 'search.clicks-fell',
  check_title: 'Clicks fell',
  severity: 'look',
  status: 'open',
  title: 'Clicks fell 34%',
  what: 'The last 7 days are well below a usual week.',
  figures: [
    { name: 'Clicks', now: 660, before: 1000, unit: '' },
    { name: 'Errors', now: 90, before: 20, unit: '', better: 'less' },
    { name: 'Average position', now: null, before: 4.2, unit: 'position' },
  ],
  began: '2026-12-08',
  since: '2026-12-10',
  day: '2026-12-14',
  created: '2026-12-15T08:00:00Z',
  changed: '2026-12-15T08:00:00Z',
  snoozed_until: null,
  over: false,
  behind: 0,
  url: `${BASE}/sites/s1/alerts?open=a1`,
}
const list: AlertList = {
  total: 3,
  counts: { open: 3, resolved: 12, dismissed: 0, snoozed: 0 },
  checked: '2026-12-14',
  alerts: [alert],
  notes: ['Turned off, so never listed: Pages rising fast.'],
}

describe('Alerts tools', () => {
  it('list_alerts starts with what the list leaves out', async () => {
    const { calls, call } = await connect([{ body: list }])
    const r = await call('list_alerts', { site_id: 's1', severity: 'look', limit: 1 })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/alerts?severity=look&site=s1&limit=1`)
    expect(text(r).startsWith('Note: Turned off')).toBe(true)
    expect(text(r)).toContain('Needs a look: Clicks fell 34% [a1], Shop (began 2026-12-08, data to 2026-12-14)')
    expect(text(r)).toContain('Clicks 660, from 1,000; Errors (lower is better) 90, from 20; Average position (lower is better) not shown, from 4.2')
    expect(text(r)).toContain('More: ask again with offset 1.')
    expect(r.structuredContent).toEqual(list)
  })

  it('list_alerts says when it was found if nobody knows when it began, and rounds no figure away', async () => {
    const row = { ...alert, began: null, figures: [{ name: 'CTR', now: 0.04, before: 0.12, unit: '%' }] }
    const { call } = await connect([{ body: { ...list, alerts: [row] } }])
    const said = text(await call('list_alerts', {}))
    expect(said).toContain('(first found in data for 2026-12-10, data to 2026-12-14)')
    expect(said).toContain('CTR 0.04%, from 0.12%')
  })

  it('list_alerts says so when a search had no position before', async () => {
    const row = { ...alert, status: 'resolved' as const, over: true, figures: [{ name: 'Position', now: 4.2, before: null, unit: 'position' }] }
    const { call } = await connect([{ body: { ...list, alerts: [row] } }])
    const said = text(await call('list_alerts', { status: 'resolved' }))
    expect(said).toContain('Position (lower is better) 4.2, no earlier position')
    expect(said).toContain('resolved 2026-12-15, over)')
    expect(said).toContain(`Check: ${alert.check}`)
  })

  it('list_alerts tells an empty list from an empty page', async () => {
    const { call } = await connect([{ body: { ...list, total: 0, alerts: [] } }, { body: { ...list, alerts: [] } }])
    expect(text(await call('list_alerts', {}))).toContain('No open alerts match.')
    expect(text(await call('list_alerts', { offset: 50 }))).toContain('None from 51: there are 3.')
  })

  it('get_alert gives what is behind it and how it is decided', async () => {
    const full: AlertDetail = {
      ...alert,
      behind: 60,
      about: 'At least 25% below a usual week.',
      notes: ['Rare searches are left out.'],
      items: Array.from({ length: 60 }, (_, n) => ({ kind: 'page' as const, name: `https://example.com/${n}`, figures: [{ name: 'Clicks', now: n, before: 90, unit: '' }] })),
      series: { name: 'Clicks', unit: '', points: [{ day: '2026-12-13', value: null }, { day: '2026-12-14', value: 90 }] },
    }
    const { calls, call } = await connect([{ body: full }])
    const r = await call('get_alert', { id: 'a1' })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/alerts/a1`)
    expect(text(r)).toContain('Note: Rare searches are left out.')
    expect(text(r)).toContain('How it is decided: At least 25% below a usual week.')
    expect(text(r)).toContain('- https://example.com/3: Clicks 3, from 90')
    expect(text(r)).toContain('And 10 more')
    expect(text(r)).toContain('2 days, 1 of them not known')
  })

  it('a misspelled field is refused before anything is asked', async () => {
    const { calls, call } = await connect([])
    const r = await call('list_alerts', { site: 's1' })
    expect(r.isError).toBe(true)
    expect(calls).toHaveLength(0)
  })
})
