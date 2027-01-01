import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi } from '../src/api.ts'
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
  const call = async (name: string, args: Record<string, unknown> = {}) => (await client!.callTool({ name, arguments: args })) as CallToolResult
  return { calls, call }
}
const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n')

const [a, b] = [{ id: 's1', name: 'Harbor' }, { id: 's2', name: 'Pine' }]
const fell = { clicks: 60, impressions: 1200, ctr: 0.05, position: 5, previous: { clicks: 100, impressions: 1500, ctr: 0.0667, position: 4 }, change: { clicks: -40, impressions: -300, position: 1 } }
const days = { start: '2026-11-03', end: '2026-11-30', compared_with: { start: '2026-10-06', end: '2026-11-02' } }

describe('tools about several sites', () => {
  it('compare_sites gives the total first, who is left out, and why a site has no change', async () => {
    const { calls, call } = await connect([{ body: {
      ...days, notes: ['Some figures can be too low.'],
      sites: [{ ...a, home: 'https://a.example/', first: '2025-01-01', last: '2026-11-30', figures: fell, partial: true, why: '' }, { ...b, home: 'https://b.example/', first: null, last: null, figures: null, partial: false, why: 'it has no figures yet' }],
      total: { figures: fell, partial: false, counted: [a], left_out: [{ ...b, why: 'waiting', said: 'it has no figures yet' }] },
    } }])
    const said = text(await call('compare_sites', { group: 'g1', compare: 'last_year' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/all-sites?compare=last_year&group=g1`)
    expect(said).toContain('Note: Some figures can be too low.')
    expect(said).toContain('Total of Harbor: 60 clicks')
    expect(said).toContain('Left out: Pine (it has no figures yet)')
    expect(said).toContain('- Harbor [s1] (can be too low): 60 clicks')
    expect(said).toContain('- Pine [s2]: no figures. it has no figures yet')
    expect(said.indexOf('Note:')).toBeLessThan(said.indexOf('Total of'))
  })

  it('sites_needing_attention says what the season explains', async () => {
    const fall = { ...a, start: '2026-11-03', end: '2026-11-30', compared_with: days.compared_with, clicks_lost: 40, beyond_the_season: 30, lost_last_year_percent: 10, cause: 'shown', page: { address: 'https://a.example/x', clicks: 25 } }
    const { call } = await connect([{ body: { stopped: [{ why: 'Reconnect Google.', sites: [b] }], falls: [fall, { ...fall, lost_last_year_percent: null, page: null }], seasonal: [], notes: [] } }, { body: { stopped: [], falls: [], seasonal: [b], notes: [] } }])
    const said = text(await call('sites_needing_attention'))
    expect(said).toContain('Figures stopped for Pine [s2]: Reconnect Google.')
    expect(said).toContain('Harbor [s1] lost 40 clicks (30 more than the season explains, as it lost 10% at this time last year)')
    expect(said).toContain('last year isn’t known')
    expect(said).toContain('Most from https://a.example/x, 25.')
    expect(text(await call('sites_needing_attention'))).toContain('Nothing needs attention.')
  })

  it('changes_across_sites gives each site’s part, and says when there is more', async () => {
    const body = { ...days, changed: [{ name: 'gutters', clicks: 60, previous: 100, change: -40, sites: [{ ...a, figures: fell }] }], competing: [], total_rows: 120, page: 1, page_size: 50, counted: [a], left_out: [], notes: [] }
    const { calls, call } = await connect([{ body }])
    const said = text(await call('changes_across_sites', { contains: 'gutter & roof' }))
    expect(calls[0]?.url).toContain('contains=gutter+%26+roof')
    expect(said).toContain('- gutters: 60 clicks, was 100\n  - Harbor [s1]: 60 clicks')
    expect(said).toContain('ask again with page 2 (120 in all)')
  })

  it('check_site_move lists the moves, then reads one, with unknown clicks never zero', async () => {
    const move = { id: 'm1', old: a, new: b, moved_on: '2026-11-01' }
    const { calls, call } = await connect([{ body: [move] }, { body: { ...move, now: days, before: days.compared_with, clicks_before: 100, clicks_old: null, clicks_new: 0, change_last_year_percent: null, pages_by_state: { missing: 2 }, pages: [{ old: ['/a', '/b'], new: null, matched_by: '', state: 'missing', clicks_before: 9, clicks_old_now: null, clicks_new_now: null }], total_rows: 1, page: 1, page_size: 50, notes: [] } }])
    expect(text(await call('check_site_move'))).toBe('- Harbor moved to Pine on 2026-11-01 [m1]')
    const said = text(await call('check_site_move', { move_id: 'm1', show: 'all' }))
    expect(calls[1]?.url).toBe(`${BASE}/api/v1/site-moves/m1?show=all`)
    expect(said).toContain('old site unknown, new site 0')
    expect(said).toContain('/a, /b → no new page (missing): 9 clicks before, now unknown old and unknown new')
  })

  it.each([['compare_sites', { from: '2026-11-01' }], ['sites_needing_attention', { site_id: 's1' }], ['changes_across_sites', { query: 'x' }], ['check_site_move', { id: 'm1' }]])('%s refuses a field it does not know', async (name, args) => {
    const { calls, call } = await connect([{ body: {} }])
    expect((await call(name, args)).isError).toBe(true)
    expect(calls).toHaveLength(0)
  })
})
