// Crawler tools: which search engines and AI tools read a site, from its own server log, through the
// public API. Every number and every caveat comes from the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { CrawledPage, CrawledRow, CrawlerList, CrawlerRows, Crawlers, Dated, OpenOptimizeApi } from './api.ts'
import { guarded, ok } from './results.ts'

const KINDS = ['search', 'ai', 'ai-answers', 'ai-training', 'seo', 'preview', 'other'] as const
const LISTS = ['pages', 'ai', 'not-visited', 'not-found'] as const

// Strict, as the Search Console tools are: a field left out without a word is an answer to another question.
const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD')
const site = z.string().min(1).describe('The site ID, from list_sites')
const start = day.optional().describe('First day, YYYY-MM-DD (default 28 days up to `end`)')
const end = day.optional().describe('Last day, YYYY-MM-DD (default yesterday, as today isn’t over)')
const compare = z
  .union([z.enum(['previous', 'last_year']), z.strictObject({ start: day, end: day })])
  .optional()
  .describe('Compare with the same number of days just before (previous), 364 days earlier (last_year), or your own dates')
const kind = z.enum(KINDS).optional().describe('One kind of crawler. `ai` is both those that answer people and those that collect pages to train models')
const crawler = z.string().min(1).optional().describe('One crawler, by its ID from get_crawlers, such as googlebot or gptbot')
const check = z
  .enum(['not_failed', 'verified', 'failed', 'all'])
  .optional()
  .describe('Anyone can use a crawler’s name. Default not_failed: all but those shown to be someone else')
const files = z.boolean().optional().describe('Pictures, scripts and the like too, and not only pages')

const READS = { readOnlyHint: true, openWorldHint: false } as const

const count = (n: number) => n.toLocaleString('en-US')
const minute = (at: string) => `${at.slice(0, 16).replace('T', ' ')} UTC`
const was = (n: number | null) => (n === null ? '' : ` (before: ${count(n)})`)

type Compare = 'previous' | 'last_year' | { start: string; end: string }
const spelled = (given?: Compare) => (typeof given === 'object' ? `${given.start}_${given.end}` : given)

/** The dates, and first what has to be known before the numbers are used. */
function heading(what: string, a: Dated): string[] {
  const against = a.compared_with ? `, compared with ${a.compared_with.start} to ${a.compared_with.end}` : ''
  return [`${what}, ${a.start} to ${a.end}${against}.`, ...a.notes.map((n) => `Note: ${n}`)]
}

function kinds(by: Record<string, number> | null): string {
  if (!by) return 'not known'
  const some = Object.entries(by).filter(([, n]) => n > 0)
  return some.length ? some.map(([k, n]) => `${k} ${count(n)}`).join(', ') : 'none'
}

export function formatCrawlers(found: Crawlers): string {
  if (found.state === 'none') return 'This site’s requests aren’t sent here yet. That is set up in the app, on the site’s Crawlers screen.'
  if (found.state === 'waiting' || !found.figures) return 'Set up, and nothing from a crawler has come in yet.'
  const f = found.figures
  const lines = heading('Requests by crawlers', f)
  lines.push(`By kind: ${kinds(f.requests)}${f.previous ? ` (before: ${kinds(f.previous)})` : ''}`)
  if (f.crawlers.length) lines.push('', 'Crawlers:')
  for (const c of f.crawlers) {
    const checks = [c.checks.verified && `${count(c.checks.verified)} verified`, c.checks.failed && `${count(c.checks.failed)} someone else`, c.checks.unknown && `${count(c.checks.unknown)} can’t be checked`].filter(Boolean)
    lines.push(`- ${c.name} [${c.id}] (${c.maker || c.kind}, ${c.kind}): ${count(c.requests)} requests${was(c.previous)}, ${count(c.pages)} pages, ${count(c.errors)} errors${checks.length ? `; ${checks.join(', ')}` : ''}${c.last ? `; last ${minute(c.last)}` : ''}`)
  }
  if (f.statuses.length) lines.push('', 'Answers given:', ...f.statuses.map((s) => `- ${s.status}: ${count(s.requests)} requests${was(s.previous)}, ${count(s.pages)} pages`))
  if (f.over_time.length) lines.push('', 'Over time:', ...f.over_time.map((p) => `- ${p.start === p.end ? p.start : `${p.start} to ${p.end}`}: ${kinds(p.requests)}${p.part ? ' (some days missing)' : ''}`))
  return lines.join('\n')
}

const STEPS = { read: 'read', asked: 'asked for, not given', never: 'not asked for', unknown: 'not known whether it was asked for' } as const

function line(row: CrawledRow): string {
  const said = [
    row.step && STEPS[row.step],
    typeof row.reads === 'number' && `given ${count(row.reads)} of ${count(row.asks ?? 0)} times`,
    typeof row.visits === 'number' && `${count(row.visits)} visits from AI tools`,
    row.requests !== undefined && `${count(row.requests)} requests${was(row.previous ?? null)}`,
    row.status && `last answer ${row.status}`,
    row.crawlers?.length && `by ${row.crawlers.map((c) => c.name).join(', ')}${(row.crawler_count ?? 0) > row.crawlers.length ? ` and ${(row.crawler_count ?? 0) - row.crawlers.length} more` : ''}`,
    row.last && `last asked for ${row.last.includes('T') ? minute(row.last) : row.last}`,
    row.closest !== undefined && (row.closest ? `closest page ${row.closest.address}` : 'no page is close'),
  ]
  return `- ${row.address}${row.title ? ` "${row.title}"` : ''}: ${said.filter(Boolean).join(', ') || 'no such request in this log'}`
}

const NAMES: Record<CrawlerList, string> = {
  pages: 'Pages crawlers asked for',
  ai: 'How far each page got with AI crawlers',
  'not-visited': 'Pages in the sitemaps with no request like the ones asked about',
  'not-found': 'Addresses crawlers asked for that were never there',
}

export function formatRows(which: CrawlerList, a: CrawlerRows, offset = 0): string {
  const lines = heading(NAMES[which], a)
  if (a.steps) lines.push(`Of all the site’s pages: ${count(a.steps.read)} read, ${count(a.steps.asked)} asked for and not given, ${count(a.steps.never)} not asked for`)
  if (a.all_pages !== undefined) lines.push(`The site has ${count(a.all_pages)} pages in its sitemaps.`)
  if (a.rows.length > 0) {
    const last = offset + a.rows.length
    lines.push('', `Rows ${count(offset + 1)}–${count(last)} of ${count(a.total_rows)}:`, ...a.rows.map(line))
    if (last < a.total_rows) lines.push(`More: ask again with offset ${last}.`)
  } else {
    lines.push(a.total_rows > 0 ? `No rows from ${count(offset + 1)}: there are ${count(a.total_rows)}.` : 'No rows.')
  }
  return lines.join('\n')
}

export function formatPage(a: CrawledPage): string {
  const lines = heading(`Crawlers on ${a.address}`, a)
  lines.push(`Requests: ${a.requests === null ? 'not known' : count(a.requests)}${a.failed ? `, and ${count(a.failed)} by someone else using a crawler’s name` : ''}. ${a.last_ever ? `The last of all was ${minute(a.last_ever)}` : 'This log has no request for it by a crawler'}.`)
  lines.push(...a.crawlers.map((c) => `- ${c.name} (${c.kind}): ${count(c.requests)} requests, last ${minute(c.last)}, answered ${c.status}`))
  if (a.latest.length) lines.push('', 'Newest single requests:', ...a.latest.map((r) => `- ${minute(r.at)}: ${r.crawler}, answered ${r.status}, ${r.check === 'failed' ? 'someone else' : r.check === 'verified' ? 'verified' : 'can’t be checked'}`))
  return lines.join('\n')
}

export function registerCrawlers(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'get_crawlers',
    {
      title: 'See which crawlers read a site',
      description:
        'Which search engines, AI tools and others asked a site for its pages, from its own server log: how often, whether it was really them, the answers they were given, and requests by kind over time. ' +
        'Days nothing came in for are not known, never zero. Read the notes in the answer and pass on any that matter.',
      inputSchema: z.strictObject({ site_id: site, start, end, compare, kind, crawler, check, files }),
      annotations: READS,
    },
    guarded(async ({ site_id, compare: beside, ...asked }: { site_id: string; compare?: Compare } & Record<string, unknown>) => {
      const found = await api.crawlers(site_id, { ...asked, compare: spelled(beside) })
      return ok(formatCrawlers(found), { ...found })
    }),
  )

  server.registerTool(
    'list_crawled_pages',
    {
      title: 'List a site’s pages by what crawlers did',
      description:
        'One of four lists of a site’s pages. `pages`: those crawlers asked for, most asked for first; with status `errors` or a code, only those answered so. ' +
        '`ai`: whether AI crawlers were given each page, were turned away, or never asked (narrow it with step), and with Google Analytics the visits each had from AI tools. Being given a page doesn’t show it was used in an answer. ' +
        '`not-visited`: pages in the sitemaps no crawler asked for. `not-found`: addresses that were never there, with the closest real page to redirect each to.',
      inputSchema: z.strictObject({
        site_id: site,
        list: z.enum(LISTS),
        start,
        end,
        compare: compare.describe('For pages and not-found only. previous, last_year or your own dates'),
        kind: kind.describe('One kind of crawler. For ai, only ai, ai-answers or ai-training'),
        crawler,
        check,
        files: files.describe('For pages and not-found only. Pictures, scripts and the like too'),
        q: z.string().optional().describe('Words the address has to have, each of them. For ai and not-visited, or the title'),
        status: z.string().regex(/^([1-5]|[1-9]\d\d|errors)$/).optional().describe('For pages only. A code (404), its first digit (5), or errors for 400 and up'),
        step: z.enum(['read', 'asked', 'never']).optional().describe('For ai only. `asked` is asked for and never given'),
        visited: z.enum(['yes', 'no', 'unsure']).optional().describe('For ai only, and with Google Analytics. yes for pages someone came to from an AI tool, no for those known to have had none, unsure for those none were found for in figures that aren’t whole'),
        sort: z.enum(['requests', 'reads', 'visits', 'last', 'crawlers', 'address']).optional().describe('Not for not-visited. For ai: reads, visits, last or address. For the others: requests, last, crawlers or address'),
        descending: z.boolean().optional().describe('Not for not-visited. Default true, but addresses come in order'),
        limit: z.number().int().min(1).max(1000).optional().describe('Rows to return, up to 1,000 (default 50)'),
        offset: z.number().int().min(0).optional().describe('Rows to skip'),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, list, compare: beside, limit, ...asked }: { site_id: string; list: CrawlerList; compare?: Compare; limit?: number; offset?: number } & Record<string, unknown>) => {
      const found = await api.crawledPages(site_id, list, { ...asked, compare: spelled(beside), limit: limit ?? 50 })
      return ok(formatRows(list, found, asked.offset), { ...found })
    }),
  )

  server.registerTool(
    'get_page_crawlers',
    {
      title: 'See which crawlers read one page',
      description: 'Who asked for one page of a site, how often, when, the answers given and the newest single requests. Give the page’s full address.',
      inputSchema: z.strictObject({ site_id: site, address: z.string().min(1).max(4000).describe('Such as https://example.com/pricing'), start, end }),
      annotations: READS,
    },
    guarded(async ({ site_id, ...asked }: { site_id: string; address: string } & Record<string, unknown>) => {
      const found = await api.crawledPage(site_id, asked)
      return ok(formatPage(found), { ...found })
    }),
  )
}
