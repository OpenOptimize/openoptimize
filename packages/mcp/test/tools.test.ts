import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'
import { afterEach, describe, expect, it } from 'vitest'
import { OpenOptimizeApi, readConfig } from '../src/api.ts'
import { createServer } from '../src/server.ts'
import { BASE, TOKEN, attempt, brief, connection, publication, savedAnswer, aiScoreOut, savedDraft, scoreOut, stubFetch, summary, type Call } from './fixtures.ts'

let client: Client | null = null

afterEach(async () => {
  await client?.close()
  client = null
})

/** A real SDK client talking to the server over a linked in-memory pair, with the API stubbed. */
async function connect(answers: { status?: number; body: unknown }[], baseUrl = BASE) {
  const { calls, fetchImpl } = stubFetch(answers)
  const sleeps: number[] = []
  const server = createServer(new OpenOptimizeApi({ baseUrl, token: TOKEN }, fetchImpl), {
    sleep: async (ms) => {
      sleeps.push(ms)
    },
  })
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair()
  await server.connect(serverSide)
  client = new Client({ name: 'test', version: '0.0.0' })
  await client.connect(clientSide)
  const call = async (name: string, args: Record<string, unknown>) => (await client!.callTool({ name, arguments: args })) as CallToolResult
  return { calls, sleeps, call }
}

const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : '')).join('\n')

const expectAuth = (c: Call) => expect(c.headers.Authorization).toBe(`Bearer ${TOKEN}`)

describe('readConfig', () => {
  it('needs both the address and the token', () => {
    const missing = readConfig({})
    expect('problems' in missing && missing.problems).toHaveLength(2)
    expect(JSON.stringify(readConfig({ OPENOPTIMIZE_URL: BASE }))).toContain('OPENOPTIMIZE_TOKEN')
  })

  it('trims a trailing slash or /api from the address', () => {
    expect(readConfig({ OPENOPTIMIZE_URL: 'https://oo.example.com/api/', OPENOPTIMIZE_TOKEN: TOKEN })).toEqual({
      baseUrl: 'https://oo.example.com',
      token: TOKEN,
    })
  })

  it('never puts the token in a problem message', () => {
    expect(JSON.stringify(readConfig({ OPENOPTIMIZE_URL: 'ftp://x', OPENOPTIMIZE_TOKEN: TOKEN }))).not.toContain(TOKEN)
  })
})

describe('the tools', () => {
  it('lists every tool', async () => {
    await connect([])
    const { tools } = await client!.listTools()
    expect(tools.map((t) => t.name).sort()).toEqual(['add_link', 'changes_across_sites', 'check_site_move', 'choose_pages', 'compare_sites', 'cover_related_searches', 'create_brief', 'find_declining_pages', 'find_missing_pages', 'find_search_opportunities', 'get_ai_score', 'get_alert', 'get_analytics_data', 'get_anonymized_queries', 'get_bing_data', 'get_branded_searches', 'get_brief', 'get_core_web_vitals', 'get_crawlers', 'get_draft', 'get_group_figures', 'get_indexing', 'get_internal_links_report', 'get_links', 'get_page_change', 'get_page_crawlers', 'get_page_indexing', 'get_page_links', 'get_search_console_data', 'get_search_updates', 'get_seo_test', 'get_sitemaps', 'list_alerts', 'list_briefs', 'list_core_web_vitals', 'list_crawled_pages', 'list_groups_of_sites', 'list_indexing_pages', 'list_moved_pages', 'list_page_changes', 'list_reports', 'list_seo_tests', 'list_shared_links', 'list_site_changes', 'list_site_groups', 'list_site_reports', 'list_sites', 'list_wordpress_connections', 'query_search_console', 'read_site_report', 'run_report', 'save_draft', 'score_draft', 'send_to_wordpress', 'set_done', 'sites_needing_attention', 'skip_link', 'wait_for_brief'])
    const score = tools.find((t) => t.name === 'score_draft')
    expect(Object.keys(score?.inputSchema.properties ?? {})).toEqual(['id', 'markdown', 'doc', 'seo_title', 'description'])
  })

  it('list_briefs sends the filters as a query', async () => {
    const { calls, call } = await connect([{ body: { items: [summary], total: 1, page: 2, page_size: 10 } }])
    const r = await call('list_briefs', { q: 'dog', state: 'ready', page: 2, page_size: 10 })
    expect(calls[0]?.method).toBe('GET')
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/briefs?q=dog&state=ready&page=2&page_size=10`)
    expectAuth(calls[0]!)
    expect(text(r)).toContain('dog grooming [b1]: ready')
    expect(r.structuredContent).toMatchObject({ total: 1, items: [{ id: 'b1' }] })
  })

  it('get_brief returns a compact summary without the raw data', async () => {
    const { calls, call } = await connect([{ body: brief }])
    const r = await call('get_brief', { id: 'b1' })
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/briefs/b1`)
    expectAuth(calls[0]!)
    expect(text(r)).toContain('essential: slicker brush 2–5')
    expect(text(r)).toContain('important: shampoo 1')
    expect(text(r)).toContain('Word count: 1200–1800 (median 1500)')
    expect(text(r)).toContain('How often should I groom my dog?')
    expect(JSON.stringify(r)).not.toContain('should not be sent')
    expect(r.structuredContent).toMatchObject({ status: 'ready', terms: [{ term: 'slicker brush', min: 2, max: 5 }, { term: 'shampoo' }] })
  })

  it('get_brief says which targets someone set, beside what they replaced', async () => {
    const targets = {
      words: { goal: 900, original: { min: 1200, max: 1800 } },
      subheadings: { min: 1, max: 3, original: { min: 5, max: null } },
      paragraphs: null,
      images: { min: 2, max: 2, original: null },
    }
    const { call } = await connect([{ body: { ...brief, targets } }, { body: brief }])
    const r = await call('get_brief', { id: 'b1' })
    expect(text(r)).toContain('Set for this brief: word goal 900 (ranking pages: 1200–1800). A guide, never scored.')
    expect(text(r)).toContain('Set for this brief: 1–3 subheadings (ranking pages: 5 or more)')
    expect(text(r)).toContain('Set for this brief: 2 images (the ranking pages gave no range)')
    expect(text(r)).not.toContain('paragraphs')
    expect(r.structuredContent).toMatchObject({ targets })
    expect(text(await call('get_brief', { id: 'b1' }))).not.toContain('Set for this brief')
  })

  it('get_brief lists the facts AI answers repeat with the writer\'s marks, never as a score', async () => {
    const { call } = await connect([{ body: brief }, { body: { ...brief, facts: [] } }])
    const r = await call('get_brief', { id: 'b1' })
    expect(text(r)).toContain('1 of 2 marked as covered by the writer; not part of the content score')
    expect(text(r)).toContain('- [x] Brush your dog before bathing. (ChatGPT, AI Overview; 3 answers)')
    expect(text(r)).toContain('- [ ] Use a dog shampoo, not a human one. (Perplexity, Claude; 2 answers)')
    expect(r.structuredContent).toMatchObject({ facts: [{ text: 'Brush your dog before bathing.', ticked: true, answers: 3 }, { ticked: false }] })
    const none = await call('get_brief', { id: 'b1' })
    expect(text(none)).toContain('What AI answers say: no facts.')
  })

  it('get_brief says which engines gave no usable answer, with facts or without', async () => {
    const missing = { ...brief, unanswered_engines: ['gemini', 'ai_mode'] }
    const { call } = await connect([{ body: missing }, { body: { ...missing, facts: [] } }, { body: { ...missing, facts: [], status: 'building' } }, { body: brief }])
    const said = 'Gemini and AI Mode gave no usable answer when this brief was built, so no facts come from them.'
    const r = await call('get_brief', { id: 'b1' })
    expect(text(r)).toContain(said)
    expect(r.structuredContent).toMatchObject({ unanswered_engines: ['Gemini', 'AI Mode'] })
    const empty = text(await call('get_brief', { id: 'b1' }))
    expect(empty).toContain(said)
    expect(empty).not.toContain('Rebuilding the brief collects them')
    // Still said while it is rebuilding, when the last build's answers are what there is.
    expect(text(await call('get_brief', { id: 'b1' }))).toContain(said)
    // An older server sends no list.
    const old = await call('get_brief', { id: 'b1' })
    expect(text(old)).not.toContain('gave no usable answer')
    expect(old.structuredContent).toMatchObject({ unanswered_engines: [] })
  })

  it('gives a non-default split as plain numbers, with no Custom weights label, and returns the weights used', async () => {
    const custom = { coverage: 1, usage: 0, structure: 0 }
    const standard = { coverage: 0.65, usage: 0.1, structure: 0.25 }
    const { call } = await connect([
      { body: { items: [{ ...summary, weights: custom }, { ...summary, id: 'b2', weights: standard }], total: 2, page: 1, page_size: 20 } },
      { body: { ...brief, weights: custom } },
      { body: { ...brief, weights: custom } },
      { body: { ...brief, weights: standard } },
    ])
    const listed = text(await call('list_briefs', {}))
    expect(listed).toMatch(/\[b1\]: ready, AU\/en\/desktop, score 42$/m)
    expect(listed).toMatch(/\[b2\]: ready, AU\/en\/desktop, score 42$/m)

    const got = await call('get_brief', { id: 'b1' })
    expect(text(got)).toContain('Draft score: 42/100. Weights: coverage 100, usage 0, structure 0.')
    expect(text(got)).not.toMatch(/custom/i)
    expect(listed).not.toMatch(/custom/i)
    expect(got.structuredContent).toMatchObject({ score: 42, weights: custom })

    const waited = await call('wait_for_brief', { id: 'b1' })
    expect(waited.structuredContent).toMatchObject({ score: 42, weights: custom })
    expect(text(waited)).not.toMatch(/custom/i)

    const plain = await call('get_brief', { id: 'b1' })
    expect(text(plain)).toContain('Draft score: 42/100')
    expect(text(plain)).not.toContain('Weights:')
    expect(plain.structuredContent).toMatchObject({ weights: standard })
  })

  it('shows a draft marked done, and set_done marks it and undoes it', async () => {
    const done = { at: '2026-12-02T03:00:00Z', by: 'Sam Owner', edited_since: false }
    const { calls, call } = await connect([
      { body: { items: [{ ...summary, done }, { ...summary, id: 'b2', done: { ...done, edited_since: true } }], total: 2, page: 1, page_size: 20 } },
      { body: { ...brief, done } },
      { body: { ...summary, done } },
      { body: { ...summary, done: null } },
    ])
    const listed = text(await call('list_briefs', { state: 'done' }))
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/briefs?state=done`)
    expect(listed).toMatch(/\[b1\]: ready, AU\/en\/desktop, score 42, done$/m)
    expect(listed).toContain('done (edited since)')

    const got = await call('get_brief', { id: 'b1' })
    expect(text(got)).toContain('Marked done by Sam Owner on 2026-12-02.')
    expect(got.structuredContent).toMatchObject({ done })

    const marked = await call('set_done', { id: 'b1', done: true })
    expect(calls[2]).toMatchObject({ method: 'PUT', url: `${BASE}/api/v1/briefs/b1/done`, body: { done: true } })
    expectAuth(calls[2]!)
    expect(text(marked)).toContain('Marked done by Sam Owner.')
    const undone = await call('set_done', { id: 'b1', done: false })
    expect(calls[3]?.body).toEqual({ done: false })
    expect(text(undone)).toContain('Not marked done.')
    expect(undone.structuredContent).toMatchObject({ done: null })
  })

  it('get_brief shows the draft\'s slug, excerpt and featured image', async () => {
    const { call } = await connect([{ body: { ...brief, slug: 'best-groomers', properties: savedDraft.properties } }])
    const r = await call('get_brief', { id: 'b1' })
    expect(text(r)).toContain('Slug: best-groomers')
    expect(r.structuredContent).toMatchObject({ slug: 'best-groomers', properties: { excerpt: 'How to groom a dog.' } })
  })

  it('get_draft reads the text, the page fields and the image "first" comes to', async () => {
    const { calls, call } = await connect([{ body: savedDraft }])
    const r = await call('get_draft', { id: 'b1' })
    expect(calls[0]).toMatchObject({ method: 'GET', url: `${BASE}/api/v1/briefs/b1/draft` })
    expectAuth(calls[0]!)
    expect(text(r)).toContain('Slug: best-groomers')
    expect(text(r)).toContain('Excerpt: How to groom a dog.')
    expect(text(r)).toContain('Featured image: first image in the draft, /api/uploads/u1 (alt: A brush)')
    expect(text(r)).toContain('Social title: Meet the groomers\nSocial description: (none, uses the meta description)\nSocial image: chosen upload, /api/uploads/u2')
    expect(r.structuredContent).toMatchObject({ slug: 'best-groomers', revision: 4, properties: { featured: { mode: 'first' } } })
  })

  it('save_draft sends only what it is given, and keeps the text and revision it was not given', async () => {
    const { calls, call } = await connect([{ body: savedDraft }, { body: savedAnswer }, { body: savedAnswer }])
    const r = await call('save_draft', { id: 'b1', slug: 'new-slug', excerpt: 'Short', featured_mode: 'chosen', featured_image: 'u2', featured_alt: 'Jar' })
    // It reads the draft first, so the words and the revision are the saved ones.
    expect(calls[0]).toMatchObject({ method: 'GET', url: `${BASE}/api/v1/briefs/b1/draft` })
    expect(calls[1]).toMatchObject({
      method: 'PUT',
      url: `${BASE}/api/v1/briefs/b1/draft`,
      body: {
        doc: savedDraft.doc,
        revision: 4,
        slug: 'new-slug',
        properties: { excerpt: 'Short', featured: { mode: 'chosen', image: 'u2', alt: 'Jar' } },
      },
    })
    expect(Object.keys(calls[1]!.body as object)).not.toContain('seo_title')
    expectAuth(calls[1]!)
    expect(text(r)).toContain('Saved revision 5.')

    // With the text and the revision given, nothing is read first, and a left-out field stays left out.
    const doc = { type: 'doc', content: [] }
    await call('save_draft', { id: 'b1', doc, revision: 5, seo_title: 'A title' })
    expect(calls).toHaveLength(3)
    expect(calls[2]?.body).toEqual({ doc, revision: 5, seo_title: 'A title' })
  })

  it('get_draft reads an install from before the social fields', async () => {
    const { excerpt, featured } = savedDraft.properties
    const { call } = await connect([{ body: { ...savedDraft, properties: { excerpt, featured } } }])
    const r = await call('get_draft', { id: 'b1' })
    expect(r.isError).toBeFalsy()
    expect(text(r)).not.toContain('Social')
  })

  it('save_draft sends the social fields it is given', async () => {
    const { calls, call } = await connect([{ body: savedAnswer }])
    await call('save_draft', { id: 'b1', doc: savedDraft.doc, revision: 4, social_title: 'Shared', social_description: '', social_image_mode: 'chosen', social_image: 'u2' })
    expect(calls[0]!.body).toEqual({ doc: savedDraft.doc, revision: 4, properties: { social: { title: 'Shared', description: '', image: { mode: 'chosen', image: 'u2' } } } })
  })

  it('save_draft reports the server\'s refusal of a bad slug', async () => {
    const { call } = await connect([{ body: savedDraft }, { status: 400, body: { detail: 'The slug can use lower case letters, digits and hyphens only' } }])
    const r = await call('save_draft', { id: 'b1', slug: 'Not Valid' })
    expect(r.isError).toBe(true)
    expect(text(r)).toContain('The slug can use lower case letters')
  })

  it('create_brief posts the keyword and options', async () => {
    const { calls, call } = await connect([{ status: 201, body: { ...brief, status: 'queued', terms: [] } }])
    const r = await call('create_brief', { keyword: 'dog grooming', country: 'US', also: ['dog wash'], choose_pages: true })
    expect(calls[0]).toMatchObject({
      method: 'POST',
      url: `${BASE}/api/v1/briefs`,
      body: { keyword: 'dog grooming', country: 'US', also: ['dog wash'], choose_pages: true },
    })
    expectAuth(calls[0]!)
    expect(calls[0]?.headers['Content-Type']).toBe('application/json')
    expect(text(r)).toContain('wait_for_brief')
  })

  it('choose_pages posts the URLs', async () => {
    const { calls, call } = await connect([{ body: { ...brief, status: 'building' } }])
    await call('choose_pages', { id: 'b1', urls: ['https://example.com/a', 'https://example.com/b'] })
    expect(calls[0]).toMatchObject({
      method: 'POST',
      url: `${BASE}/api/v1/briefs/b1/pages`,
      body: { urls: ['https://example.com/a', 'https://example.com/b'] },
    })
    expectAuth(calls[0]!)
  })

  it('choose_pages posts added addresses beside the listed ones', async () => {
    const { calls, call } = await connect([{ body: { ...brief, status: 'building' } }])
    await call('choose_pages', { id: 'b1', urls: ['https://example.com/a'], added: ['https://mine.example/guide'] })
    expect(calls[0]?.body).toEqual({ urls: ['https://example.com/a'], added: ['https://mine.example/guide'] })
  })

  it('cover_related_searches posts the searches and the pages picked so far', async () => {
    const { calls, call } = await connect([{ body: { ...brief, status: 'queued' } }])
    const r = await call('cover_related_searches', { id: 'b1', also: ['dog wash'], urls: ['https://example.com/a'] })
    expect(calls[0]).toMatchObject({ method: 'POST', url: `${BASE}/api/v1/briefs/b1/also`, body: { also: ['dog wash'], urls: ['https://example.com/a'] } })
    expect(text(r)).toContain('wait_for_brief')
  })

  it('score_draft turns Markdown into blocks and leaves the scoring to the server', async () => {
    const { calls, call } = await connect([{ body: scoreOut }])
    const r = await call('score_draft', { id: 'b1', markdown: '# Dog grooming\n\nUse shampoo.', seo_title: 'Dog grooming', description: 'How to' })
    expect(calls[0]).toMatchObject({
      method: 'POST',
      url: `${BASE}/api/v1/briefs/b1/score`,
      body: {
        blocks: [
          { type: 'h1', text: 'Dog grooming' },
          { type: 'p', text: 'Use shampoo.' },
        ],
        seo_title: 'Dog grooming',
        description: 'How to',
      },
    })
    expectAuth(calls[0]!)
    expect(text(r)).toContain('Score 57/100 (coverage 50%, usage 60%, structure 75%)')
    expect(text(r)).toContain('Missing: slicker brush 0 (aim 2–5)')
    expect(text(r)).toContain('Keyword in the title: Put dog grooming in the H1.')
    expect(text(r).indexOf('Use slicker brush')).toBeLessThan(text(r).indexOf('Add a subheading'))
    expect(r.structuredContent).toMatchObject({ score: 57 })
  })

  it('get_ai_score says what is covered, what is not and what disagrees', async () => {
    const { calls, call } = await connect([{ body: aiScoreOut }])
    const r = await call('get_ai_score', { id: 'b1' })
    expect(calls[0]).toMatchObject({ method: 'GET', url: `${BASE}/api/v1/briefs/b1/ai-score` })
    expectAuth(calls[0]!)
    for (const line of ['AI search score 62/100', 'ranking pages average 48 (5 pages)', 'changed after the last check', '"Brush once a year." (AI answers: Brush weekly.)', '- Use a slicker brush. (4 answers) +12.3', 'Sections are short: Split the long section +3.3']) expect(text(r)).toContain(line)
    expect(text(r)).not.toContain('Trim the nails.')
    expect(r.structuredContent).toMatchObject({ score: 62 })
  })

  it('get_ai_score lists an ignored fact apart from those still to cover', async () => {
    const points = aiScoreOut.points.map((p) => (p.text === 'Use a slicker brush.' ? { ...p, ignored: true } : p))
    const { call } = await connect([{ body: { ...aiScoreOut, points } }])
    const said = text(await call('get_ai_score', { id: 'b1' }))
    const [todo, ignored] = said.split('Skipped, so leave these out of the draft.')
    expect(todo).toContain('- Brush weekly.')
    expect(todo).not.toContain('Use a slicker brush.')
    expect(ignored).toContain('- Use a slicker brush.')
    expect(said).toContain('AI search score 62/100')
  })

  it('get_brief marks an ignored fact, and takes one from an older server as not ignored', async () => {
    const facts = brief.facts!.map((f, i) => (i === 1 ? { ...f, ignored: true } : f))
    const { call } = await connect([{ body: { ...brief, facts } }, { body: { ...brief, facts: facts.map((f) => ({ ...f, ticked: true })) } }])
    const r = await call('get_brief', { id: 'b1' })
    expect(text(r).match(/skipped: not for this draft/g)).toHaveLength(1)
    expect(r.structuredContent).toMatchObject({ facts: [{ ignored: false }, { ignored: true }] })
    // Covered anyway, so nothing asks an agent to take it out.
    expect(text(await call('get_brief', { id: 'b1' }))).not.toContain('not for this draft')
  })

  it('get_ai_score says why there is no score', async () => {
    const { call } = await connect([{ body: { ...aiScoreOut, score: null, why: 'unchecked', parts: { ...aiScoreOut.parts, coverage: null } } }])
    expect(text(await call('get_ai_score', { id: 'b1' }))).toContain('No AI search score yet: someone has to press Check in the app')
  })

  it('score_draft passes a Tiptap document through as it is', async () => {
    const doc = { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Hi' }] }] }
    const { calls, call } = await connect([{ body: scoreOut }])
    await call('score_draft', { id: 'b1', doc })
    expect(calls[0]?.body).toEqual({ doc, seo_title: '', description: '' })
  })

  it('score_draft wants exactly one of markdown and doc', async () => {
    const { calls, call } = await connect([])
    const neither = await call('score_draft', { id: 'b1' })
    const both = await call('score_draft', { id: 'b1', markdown: 'x', doc: { type: 'doc' } })
    expect(neither.isError).toBe(true)
    expect(both.isError).toBe(true)
    expect(calls).toHaveLength(0)
  })

  it('reports the server message as a tool error', async () => {
    const { call } = await connect([{ status: 409, body: { detail: 'This brief is not ready yet.' } }])
    const r = await call('score_draft', { id: 'b1', markdown: 'Hello' })
    expect(r.isError).toBe(true)
    expect(text(r)).toBe('OpenOptimize said: This brief is not ready yet. (HTTP 409)')
  })

  it('never shows the token when the server cannot be reached', async () => {
    const server = createServer(
      new OpenOptimizeApi({ baseUrl: BASE, token: TOKEN }, async () => {
        throw new TypeError('fetch failed')
      }),
    )
    const [clientSide, serverSide] = InMemoryTransport.createLinkedPair()
    await server.connect(serverSide)
    client = new Client({ name: 'test', version: '0.0.0' })
    await client.connect(clientSide)
    const r = (await client.callTool({ name: 'get_brief', arguments: { id: 'b1' } })) as CallToolResult
    expect(r.isError).toBe(true)
    expect(text(r)).toBe(`Could not reach OpenOptimize at ${BASE}: fetch failed`)
    expect(JSON.stringify(r)).not.toContain(TOKEN)
  })

  it('wait_for_brief checks every 5 seconds until the brief is ready', async () => {
    const { calls, sleeps, call } = await connect([
      { body: { ...brief, status: 'queued' } },
      { body: { ...brief, status: 'building', progress: 'Reading pages' } },
      { body: brief },
    ])
    const r = await call('wait_for_brief', { id: 'b1' })
    expect(calls).toHaveLength(3)
    for (const c of calls) expect(c.url).toBe(`${BASE}/api/v1/briefs/b1`)
    expect(sleeps).toEqual([5000, 5000])
    expect(r.structuredContent).toMatchObject({ status: 'ready', settled: true, waited_seconds: 10 })
  })

  it('wait_for_brief sends progress when the client asks for it', async () => {
    await connect([{ body: { ...brief, status: 'building', progress: 'Reading pages' } }, { body: brief }])
    const seen: (string | undefined)[] = []
    const r = (await client!.callTool({ name: 'wait_for_brief', arguments: { id: 'b1' } }, undefined, {
      onprogress: (p) => {
        seen.push(p.message)
      },
    })) as CallToolResult
    expect(seen).toEqual(['building: Reading pages'])
    expect(r.structuredContent).toMatchObject({ status: 'ready' })
  })

  it('wait_for_brief stops at its time limit', async () => {
    const building = { body: { ...brief, status: 'building' } }
    const { sleeps, call } = await connect([building, building, building, building])
    const r = await call('wait_for_brief', { id: 'b1', timeout_seconds: 12 })
    expect(sleeps).toEqual([5000, 5000, 2000])
    expect(r.isError).toBeFalsy()
    expect(text(r)).toContain('Still building after 12 seconds')
    expect(r.structuredContent).toMatchObject({ settled: false })
  })

  it('wait_for_brief returns at once when pages are waiting to be chosen', async () => {
    const { sleeps, call } = await connect([{ body: { ...brief, status: 'choosing', found: [{ url: 'https://example.com/c', title: 'C' }], related: ['dog wash'] } }])
    const r = await call('wait_for_brief', { id: 'b1' })
    expect(sleeps).toEqual([])
    expect(text(r)).toContain('cover_related_searches: dog wash')
    expect(text(r)).toContain('1. https://example.com/c — C')
  })
})

describe('bearer token transport', () => {
  it('rejects remote HTTP before handing a token to fetch', () => {
    const baseUrl = 'http://openoptimize.example.test'
    const { calls, fetchImpl } = stubFetch([])
    expect(() => new OpenOptimizeApi({ baseUrl, token: TOKEN }, fetchImpl)).toThrow(/HTTPS/)
    expect(calls).toEqual([])
    expect(readConfig({ OPENOPTIMIZE_URL: baseUrl, OPENOPTIMIZE_TOKEN: TOKEN })).toHaveProperty('problems')
  })

  it.each(['http://localhost:8000', 'http://127.0.0.1:8000', 'http://[::1]:8000'])(
    'allows loopback HTTP at %s', async (baseUrl) => {
      const { calls, fetchImpl } = stubFetch([{ body: { items: [] } }])
      await new OpenOptimizeApi({ baseUrl, token: TOKEN }, fetchImpl).listBriefs()
      expect(calls[0]?.headers.Authorization).toBe(`Bearer ${TOKEN}`)
    },
  )

  it('does not follow redirects when sending a bearer token', async () => {
    let redirect: RequestRedirect | undefined
    const api = new OpenOptimizeApi({ baseUrl: 'https://oo.example.test', token: TOKEN }, async (_, init) => {
      redirect = init?.redirect
      return new Response(null, { status: 302, headers: { Location: 'http://oo.example.test' } })
    })
    await expect(api.listBriefs()).rejects.toThrow(/302/)
    expect(redirect).toBe('error')
  })
})

describe('WordPress', () => {
  it('lists the connections, with what may be done on each', async () => {
    const { calls, call } = await connect([{ body: [connection, { ...connection, id: 'c2', name: 'Staging', suspended: true, reason: 'Reconnect it.' }] }])
    const r = await call('list_wordpress_connections', {})
    expect(calls[0]?.url).toBe(`${BASE}/api/v1/connections`)
    expectAuth(calls[0]!)
    expect(text(r)).toContain('Live [c1]: https://example.com/, drafts and review only. Time zone Australia/Sydney.')
    expect(text(r)).toContain('Staging [c2]: https://example.com/, not usable now. Reconnect it.')
    expect(r.structuredContent).toMatchObject({ connections: [{ id: 'c1' }, { id: 'c2' }] })
  })

  it('says how to connect one when there is none', async () => {
    const { call } = await connect([{ body: [] }])
    expect(text(await call('list_wordpress_connections', {}))).toContain('Settings, under Publishing')
  })

  it('sends a draft as it is filed and waits until it is there', async () => {
    const { calls, sleeps, call } = await connect([{ status: 202, body: attempt('sending') }, { body: publication('sending') }, { body: publication('sent') }])
    const r = await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' })
    expect(calls.map((c) => [c.method, c.url.replace(`${BASE}/api/v1`, '')])).toEqual([
      ['POST', '/briefs/b1/publications/c1/send'],
      ['GET', '/publications/p1'],
      ['GET', '/publications/p1'],
    ])
    expect(calls[0]?.body).toEqual({})
    expect(sleeps).toEqual([5000])
    expect(r.isError).toBeFalsy()
    expect(text(r)).toContain('Sent to WordPress as draft: https://example.com/?p=9')
    expect(r.structuredContent).toMatchObject({ attempt: { status: 'sent' }, publication: { id: 'p1' } })
  })

  it('says how it is filed with the send, and passes live and the revision on only when given', async () => {
    const { calls, call } = await connect([{ status: 202, body: attempt('sending') }, { body: publication('sent') }])
    await call('send_to_wordpress', { id: 'b1', connection_id: 'c1', status: 'future', date: '2027-01-05T09:00', live: true, revision: 4 })
    expect(calls[0]?.body).toEqual({ settings: { status: 'future', date: '2027-01-05T09:00' }, live: true, revision: 4 })
    expect(calls).toHaveLength(2)
  })

  it('says why it was refused', async () => {
    const { calls, call } = await connect([{ status: 403, body: { detail: 'API tokens can\'t publish live on this site.' } }])
    const r = await call('send_to_wordpress', { id: 'b1', connection_id: 'c1', status: 'publish', live: true })
    expect(r.isError).toBe(true)
    expect(text(r)).toContain('API tokens can\'t publish live')
    expect(calls).toHaveLength(1)
  })

  it('gives the choices when the post was changed in WordPress, and does not choose', async () => {
    const { calls, call } = await connect([{ status: 202, body: attempt('sending') }, { body: publication('conflict') }])
    const r = await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' })
    expect(r.isError).toBe(true)
    expect(text(r)).toContain('The post was changed in WordPress')
    expect(text(r)).toContain('- {"overwrite":"abc"}')
    expect(text(r)).toContain('- {"as_new":true}')
    expect(calls).toHaveLength(2)
  })

  it('names the post that is there already', async () => {
    const base = publication('conflict')
    const found = { id: 12, type: 'page', title: 'Dog beds', status: 'publish', slug: 'dog-beds', by: 'source' as const }
    const exists = { ...base, conflict: { ...base.conflict!, why: 'exists' as const, detail: 'It is there already.', link: 'https://example.com/dog-beds/', found, choices: [{ overwrite: 'abc', live: true }, { as_new: true }] } }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: exists }])
    const said = text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))
    expect(said).toContain('The draft was brought in from: "Dog beds" (page, publish) https://example.com/dog-beds/')
    expect(said).toContain('- {"overwrite":"abc","live":true}')
  })

  it('says what updating the post would do', async () => {
    const base = publication('conflict')
    const moves = { was: 'https://example.com/beds/', now: 'https://example.com/dog-beds/' }
    const does = { ...base, conflict: { ...base.conflict!, moves, status_change: { was: 'pending', now: 'draft' }, replaces: ['title', 'content', 'seo_title'] } }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: does }])
    const said = text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))
    expect(said).toContain('changes its address from https://example.com/beds/ to https://example.com/dog-beds/.')
    expect(said).toContain('changes its status from pending to draft.')
    expect(said).toContain('replaces: title, content, seo_title.')
  })

  it('says when the site could not be checked', async () => {
    const base = publication('conflict')
    const unchecked = { ...base, conflict: { ...base.conflict!, why: 'unchecked' as const, detail: 'OpenOptimize couldn\'t check.', choices: [{ as_new: true }, {}] } }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: unchecked }])
    const said = text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))
    expect(said).toContain('couldn\'t check')
    expect(said).toContain('- {"as_new":true}\n- nothing, to try the same again')
  })

  it('says how to try again when it would go live, and names a page it could not read', async () => {
    const base = publication('conflict')
    const unread = { ...base, conflict: { ...base.conflict!, why: 'unchecked' as const, detail: 'Found but not read.', link: 'https://example.com/dog-beds/', choices: [{ as_new: true }, { live: true }] } }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: unread }])
    const said = text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))
    expect(said).toContain('- {"live":true}, to try the same again')
    expect(said).toContain('https://example.com/dog-beds/')
  })

  it('says when only the part after "?" differs', async () => {
    const base = publication('conflict')
    const found = { id: 12, type: 'page', title: 'Dog beds', status: 'publish', slug: 'dog-beds', by: 'near' as const }
    const near = { ...base, conflict: { ...base.conflict!, why: 'exists' as const, found } }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: near }])
    expect(text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))).toContain('may be another page: "Dog beds"')
  })

  it('sends again with the choice', async () => {
    const { calls, call } = await connect([{ status: 202, body: attempt('sending') }, { body: publication('sent') }])
    await call('send_to_wordpress', { id: 'b1', connection_id: 'c1', overwrite: 'abc' })
    expect(calls[0]?.body).toEqual({ overwrite: 'abc' })
  })

  it('does not say it was sent when an earlier try had', async () => {
    const sent = publication('sent')
    const older = { ...sent, attempts: [{ ...sent.attempts[0]!, left_out: { adopted: true, older: true } }] }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: older }])
    expect(text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))).toMatch(/^This draft was NOT sent/)
  })

  it('says when the site has nowhere for the SEO fields', async () => {
    const sent = publication('sent')
    const nowhere = { ...sent, attempts: [{ ...sent.attempts[0]!, left_out: { seo: ['title'], seo_nowhere: true } }] }
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { body: nowhere }])
    const said = text(await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' }))
    expect(said).toContain('The SEO title could not be sent')
    expect(said).not.toContain('did not confirm')
  })

  it('says a send continues when its result can not be read', async () => {
    const { call } = await connect([{ status: 202, body: attempt('sending') }, { status: 502, body: { detail: 'Bad gateway' } }])
    const r = await call('send_to_wordpress', { id: 'b1', connection_id: 'c1' })
    expect(r.isError).toBe(true)
    expect(text(r)).toContain('do not send it again now. Look at publication p1')
  })

  it('says why it failed, and stops waiting in time', async () => {
    const failed = await connect([{ status: 202, body: attempt('sending') }, { body: publication('failed') }])
    const r = await failed.call('send_to_wordpress', { id: 'b1', connection_id: 'c1' })
    expect(r.isError).toBe(true)
    expect(text(r)).toBe('Not sent. This site was disconnected.')
    await client?.close()
    const slow = await connect([{ status: 202, body: attempt('sending') }, ...Array.from({ length: 3 }, () => ({ body: publication('sending') }))])
    expect(text(await slow.call('send_to_wordpress', { id: 'b1', connection_id: 'c1', timeout_seconds: 8 }))).toContain('Still sending after 8 seconds')
    expect(slow.sleeps).toEqual([5000, 3000])
  })
})
