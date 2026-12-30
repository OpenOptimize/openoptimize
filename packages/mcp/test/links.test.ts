import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, type DraftLinks, type LinkPage } from '../src/api.ts'
import { createServer } from '../src/server.ts'
import { BASE, TOKEN, stubFetch } from './fixtures.ts'

let client: Client | null = null
afterEach(async () => {
  await client?.close()
  client = null
})

async function connect(answers: { status?: number; body: unknown }[]) {
  const { calls, fetchImpl } = stubFetch(answers)
  const [a, b] = InMemoryTransport.createLinkedPair()
  await createServer(new OpenOptimizeApi({ baseUrl: BASE, token: TOKEN }, fetchImpl)).connect(b)
  client = new Client({ name: 'test', version: '0.0.0' })
  await client.connect(a)
  const call = async (name: string, args: Record<string, unknown>) => (await client!.callTool({ name, arguments: args })) as CallToolResult
  return { calls, call }
}
const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n')

const SITE = 'https://bakery.example'
const page = (path: string, state: LinkPage['state'], more: Partial<LinkPage> = {}): LinkPage => ({
  address: SITE + path, title: path.slice(1), state, terms: ['rye flour'], competes: false, place: null, places: [], phrase: null, source: null, impressions: null, ...more,
})
const links: DraftLinks = {
  brief_id: 'b1', revision: 4, state: 'ready', site: 'Bakery', read: 30, related: 5,
  pages: [
    page('/rye', 'good', { place: '0:9-18', places: ['0:9-18', '1:4-13'], phrase: 'rye flour', source: 'search', impressions: 50 }),
    page('/mill', 'check', { place: '0:30-40', places: ['0:30-40'], phrase: 'stone mill', competes: true }),
    page('/oven', 'no_words', { phrase: 'Rye flour ovens', source: 'title' }),
    page('/shop', 'linked', { place: '2:0-4' }),
    page('/old', 'skipped'),
  ],
  places: {
    '0:9-18': { words: 'Rye flour', sentence: 'Rye flour is dark!', block: 'p' },
    '1:4-13': { words: 'rye flour', sentence: 'Buy rye flour here.', block: 'p' },
    '0:30-40': { words: 'stone mill', sentence: 'A stone mill helps.', block: 'p' },
    '2:0-4': { words: 'Shop', sentence: 'Shop with us.', block: 'li' },
  },
}

describe('the link tools', () => {
  it('lists the pages asked for with the reason, words and sentence, and the same facts as an object', async () => {
    const { calls, call } = await connect([{ body: links }])
    const got = await call('get_links', { id: 'b1', states: ['good', 'check', 'no_words', 'linked', 'skipped'] })
    expect(calls[0]).toMatchObject({ method: 'GET', url: `${BASE}/api/v1/briefs/b1/links` })
    expect(got.structuredContent).toEqual(links)
    const said = text(got)
    for (const part of [
      '5 of the 30 pages read on Bakery share a term with this brief. Draft revision 4.',
      "Good matches: the draft has the page's own words (1)",
      'Matched "rye flour" (a Search Console search, shown 50 times)',
      'At 0:9-18 (best), 1:4-13',
      '0:9-18 "Rye flour" in: Rye flour is dark!',
      '1:4-13 "rye flour" in: Buy rye flour here.',
      'Matched "stone mill" (a term of the brief)',
      'the two may compete',
      'Words to try: "Rye flour ovens"',
      '2:0-4 "Shop" in: Shop with us.',
      'Skipped (1)',
    ]) expect(said).toContain(part)
  })

  it('gives only the states asked for, and their places', async () => {
    const { call } = await connect([{ body: links }])
    const got = (await call('get_links', { id: 'b1', states: ['check'] })).structuredContent as DraftLinks
    expect([got.pages.map((p) => p.state), Object.keys(got.places)]).toEqual([['check'], ['0:30-40']])
  })

  it('starts with those that can be linked, and counts the rest', async () => {
    const { call } = await connect([{ body: { ...links, related: 900 } }])
    const got = await call('get_links', { id: 'b1' })
    expect((got.structuredContent as DraftLinks).pages.map((p) => p.state)).toEqual(['good', 'check'])
    expect(text(got)).toContain('Only the 5 most related are checked')
    expect(text(got)).toContain('(1, not listed: ask for the state "no_words")')
    expect(text(got)).not.toContain('Rye flour ovens')
  })

  it('says when none are in the states asked for', async () => {
    const { call } = await connect([{ body: { ...links, pages: links.pages.filter((p) => p.state !== 'linked') } }])
    expect(text(await call('get_links', { id: 'b1', states: ['linked'] }))).toContain('None are linked.')
  })

  it('gives each place once, however many pages and places there are', async () => {
    const names = Array.from({ length: 500 }, (_, n) => `${n}:0-9`)
    const places = Object.fromEntries(names.map((n) => [n, { words: 'rye flour', sentence: 'Rye flour is dark!', block: 'p' }]))
    const pages = names.map((n) => page(`/p${n}`, 'check', { place: names[0], places: names, phrase: 'rye flour' }))
    const { call } = await connect([{ body: { ...links, related: 500, pages, places } }])
    expect(text(await call('get_links', { id: 'b1' })).split('Rye flour is dark!')).toHaveLength(501)
  })

  it('says why there are none', async () => {
    for (const [state, said] of [['no_site', 'has no site'], ['no_brief', 'not built yet'], ['unread', 'have been read yet']] as const) {
      const { call } = await connect([{ body: { ...links, state, site: null, read: 0, related: 0, pages: [], places: {} } }])
      expect(text(await call('get_links', { id: 'b1' }))).toContain(said)
      await client?.close()
    }
  })

  it('adds a link, and passes on why one was refused', async () => {
    const added = { revision: 5, score: 61, words: 300, address: `${SITE}/rye`, place: links.places['1:4-13'] }
    const { calls, call } = await connect([{ body: added }, { status: 409, body: { detail: 'The draft already links to that page' } }])
    const got = await call('add_link', { id: 'b1', address: `${SITE}/rye`, revision: 4, place: '1:4-13' })
    expect(calls[0]).toMatchObject({ method: 'POST', url: `${BASE}/api/v1/briefs/b1/links`, body: { address: `${SITE}/rye`, revision: 4, place: '1:4-13' } })
    expect(text(got)).toBe(`Linked "rye flour" to ${SITE}/rye in: Buy rye flour here.\nSaved revision 5.`)
    const refused = await call('add_link', { id: 'b1', address: `${SITE}/rye`, revision: 5 })
    expect([refused.isError, text(refused)]).toEqual([true, 'OpenOptimize said: The draft already links to that page (HTTP 409)'])
  })

  it('skips a page and brings it back', async () => {
    const { calls, call } = await connect([{ body: { skipped: [`${SITE}/rye`] } }, { body: { skipped: [] } }])
    expect(text(await call('skip_link', { id: 'b1', address: `${SITE}/rye` }))).toContain('Skipped https://bakery.example/rye')
    expect(text(await call('skip_link', { id: 'b1', address: `${SITE}/rye`, skipped: false }))).toContain('Brought back')
    expect(calls.map((c) => c.body)).toEqual([{ address: `${SITE}/rye`, skipped: true }, { address: `${SITE}/rye`, skipped: false }])
    await client?.close()
    const still = await connect([{ body: { skipped: [`${SITE}/rye`] } }])
    expect(text(await still.call('skip_link', { id: 'b1', address: `${SITE}/rye`, skipped: false }))).toContain('is still skipped')
  })
})
