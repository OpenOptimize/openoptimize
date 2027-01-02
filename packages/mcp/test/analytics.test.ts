import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type AnalyticsAnswer, type MissingAnswer } from '../src/api.ts'
import { createServer } from '../src/server.ts'
import { BASE, TOKEN, stubFetch } from './fixtures.ts'

let client: Client | null = null

afterEach(async () => {
  await client?.close()
  client = null
})

async function connect(body: unknown) {
  const { calls, fetchImpl } = stubFetch([{ body }])
  const server = createServer(new OpenOptimizeApi({ baseUrl: BASE, token: TOKEN }, fetchImpl))
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair()
  await server.connect(serverSide)
  client = new Client({ name: 'test', version: '0.0.0' })
  await client.connect(clientSide)
  const call = async (name: string, args: Record<string, unknown>) => (await client!.callTool({ name, arguments: args })) as CallToolResult
  return { calls, call }
}

const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n')
const visits = { sessions: 1200, new_people: 800, engagement: 0.5, time: 31.5, key_events: 4.5, revenue: null }

const answer: AnalyticsAnswer = {
  start: '2026-11-01',
  end: '2026-11-28',
  compared_with: { start: '2026-10-04', end: '2026-10-31' },
  currency: 'AUD',
  total: visits,
  total_before: { ...visits, sessions: 900, revenue: 1500 },
  total_rows: 3,
  notes: ['2 days of these dates have no figures. They are unknown, not 0.'],
  rows: [{ name: 'Organic Search', now: visits, before: null }],
}

const missing: MissingAnswer = {
  start: '2026-11-01',
  end: '2026-11-28',
  compared_with: null,
  titles: ['page not found'],
  total_rows: 1,
  notes: ['A missing page whose title says something else isn’t here.'],
  rows: [{ address: 'https://example.com/lights', title: 'Page not found', views: 3, before: null, came_from: [{ source: 'chatgpt.com', views: 3 }], ai_tools: [{ source: 'ChatGPT', views: 3 }], likely_made_up: true, was_a_page: false, closest_page: 'https://example.com/kitchen-lights' }],
}

describe('Google Analytics tools', () => {
  it('asks what was asked, and says what is missing before the figures', async () => {
    const { calls, call } = await connect(answer)
    const r = await call('get_analytics_data', { site_id: 's1', what: 'channels', compare: 'previous', limit: 1 })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/analytics?compare=previous&limit=1&what=channels`)
    const said = text(r)
    expect(said.indexOf('unknown, not 0')).toBeLessThan(said.indexOf('Total:'))
    expect(said).toContain('- Organic Search: 1,200 sessions, 800 new people, 50.0% engaged, 31.5 s each, 4.5 key events, revenue unknown')
    expect(said).toContain('(before: 900 sessions')
    expect(said).toContain('revenue 1,500 AUD')
    expect(said).toContain('More: ask again with offset 1.')
  })

  it('says only key events for a list of those', async () => {
    const none = { sessions: null, new_people: null, engagement: null, time: null, revenue: null }
    const { call } = await connect({ ...answer, rows: [{ name: 'form_sent', now: { ...none, key_events: 2 }, before: null }] })
    expect(text(await call('get_analytics_data', { site_id: 's1', what: 'events' }))).toContain('- form_sent: 2 key events\n')
  })

  it('lists missing pages with where each could lead', async () => {
    const { calls, call } = await connect(missing)
    const said = text(await call('find_missing_pages', { site_id: 's1' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/sites/s1/analytics/not-found?`)
    expect(said).toContain('- https://example.com/lights: 3 views; from chatgpt.com 3; likely made up by an AI tool; closest page https://example.com/kitchen-lights')
  })

  it('refuses a field it doesn’t know', async () => {
    const { calls, call } = await connect(answer)
    expect((await call('get_analytics_data', { site_id: 's1', chanel: 'Direct' })).isError).toBe(true)
    expect(calls).toHaveLength(0)
  })
})
