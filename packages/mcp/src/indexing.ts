// Google's index and Core Web Vitals, through the public API. Every number and every caveat comes from
// the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { IndexedPage, IndexedPageDetail, IndexedPages, IndexingQuestion, IndexStanding, Sitemaps, VitalsFigures, VitalsPage, VitalsPages, VitalsQuestion, VitalsStanding } from './api.ts'
import type { OpenOptimizeApi } from './api.ts'
import { guarded, ok } from './results.ts'

const NEEDS = ['dropped', 'new-out', 'sitemap-out', 'other-address', 'clicks-no-sitemap', 'stale'] as const
const NEED_NAMES: Record<string, string> = {
  dropped: 'dropped out of the index',
  'new-out': 'new and still not indexed after 14 days',
  'sitemap-out': 'in the sitemap but not indexed',
  'other-address': 'Google picked another address',
  'clicks-no-sitemap': 'have clicks but are not in the sitemap',
  stale: 'not crawled for 90 days',
}
const STATES = ['passes', 'fails', 'unsure', 'none', 'unknown'] as const
const STATE_NAMES: Record<string, string> = { passes: 'passes', fails: 'does not pass', unsure: 'not enough data to say', none: 'no data (not known, neither fast nor slow)', unknown: 'no answer from Google yet' }
const DEVICES = ['phone', 'desktop'] as const

// Strict, so a misspelled field is refused and not silently left out of the question.
const site = z.string().min(1).describe('The site ID, from list_sites')
const address = z.string().min(1).describe('The page’s full address, such as https://example.com/guide')
const q = z.string().max(200).optional().describe('Words the title or address has to hold')
const direction = z.enum(['asc', 'desc']).optional()
const limit = z.number().int().min(1).max(5000).optional().describe('Rows to return, up to 5,000 (default 50)')
const offset = z.number().int().min(0).optional().describe('Rows to skip')

const READS = { readOnlyHint: true, openWorldHint: false } as const

const count = (n: number) => n.toLocaleString('en-AU')
const day = (when: string | null) => (when === null ? 'never' : when.slice(0, 10))
const clicks = (n: number | null) => (n === null ? '' : `, ${count(n)} clicks`)
const notes = (list: string[]) => list.map((n) => `Note: ${n}`)
const orUnknown = (n: number | null) => (n === null ? 'not known' : count(n))

/** The part of the answer there is, and how to ask for the rest. */
function part(shown: number, total: number, from: number): string[] {
  if (total === 0) return ['No pages match.']
  if (shown === 0) return [`No rows from ${count(from + 1)}: there are ${count(total)}.`]
  return [`Rows ${count(from + 1)}–${count(from + shown)} of ${count(total)}:`]
}
const more = (shown: number, total: number, from: number) => (shown > 0 && from + shown < total ? [`More: ask again with offset ${from + shown}.`] : [])

export function formatIndexing(a: IndexStanding): string {
  const lines = [`${count(a.pages)} pages: ${count(a.indexed)} indexed, ${count(a.not_indexed)} not indexed, ${count(a.unknown)} not known.`, ...notes(a.notes)]
  if (a.reasons.length > 0) lines.push('', 'What Google says:', ...a.reasons.map((r) => `- ${r.reason || 'No reason given'}: ${count(r.pages)} pages (${r.indexed ? 'indexed' : 'not indexed'})${r.meaning ? `. ${r.meaning}` : ''}`))
  const needs = a.needs.filter((n) => n.pages !== 0)
  if (needs.length > 0) lines.push('', 'Needs attention:', ...needs.map((n) => `- ${n.need} (${NEED_NAMES[n.need] ?? n.need}): ${orUnknown(n.pages)}${n.least ? ' or more' : ''}`))
  const first = a.days[0]
  const last = a.days.at(-1)
  if (first && last && first !== last) lines.push('', `Over time: ${count(first.indexed)} of ${count(first.checked)} checked were indexed on ${first.day}, ${count(last.indexed)} of ${count(last.checked)} on ${last.day}. Every day is in the structured answer.`)
  return lines.join('\n')
}

function indexed(p: IndexedPage): string {
  const said = p.status === 'unknown' ? 'not known' : `${p.status === 'indexed' ? 'indexed' : 'not indexed'} (${p.reason})`
  const other = p.google_address ? `, Google shows ${p.google_address} instead` : ''
  return `${p.address}: ${said}${clicks(p.clicks)}${p.status === 'unknown' ? '' : `, last crawled ${day(p.crawled)}`}${other}${p.needs.length ? `. Needs attention: ${p.needs.join(', ')}` : ''}`
}

export function formatIndexedPages(a: IndexedPages, from = 0): string {
  return [...notes(a.notes), ...part(a.rows.length, a.total_rows, from), ...a.rows.map((p) => `- ${indexed(p)}`), ...more(a.rows.length, a.total_rows, from)].join('\n')
}

export function formatIndexedPage(p: IndexedPageDetail): string {
  const lines = [indexed(p), ...notes(p.notes)]
  if (p.meaning) lines.push(p.meaning)
  if (p.tried) lines.push(`Google was last asked: ${day(p.tried)}.`)
  if (p.error) lines.push(p.error === 'bad-address' ? 'It doesn’t take this address.' : 'It gave no answer that time.')
  if (p.checked && p.checked !== p.tried) lines.push(`It last answered: ${day(p.checked)}.`)
  if (p.own_address) lines.push(`Its canonical tag names ${p.own_address}.`)
  for (const [name, value] of [['robots.txt', p.robots], ['Indexing', p.indexing], ['Reading the page', p.fetch]] as const) if (value) lines.push(`${name}: ${value}`)
  for (const r of p.rich) lines.push(`Rich result: ${r.type}, ${count(r.items)}${r.issues.map((i) => `; ${i.error ? 'error' : 'warning'}: ${i.message}`).join('')}`)
  if (p.history.length > 0) lines.push('', 'History, newest first:', ...p.history.map((c) => `- ${day(c.seen)}: ${c.status}${c.reason ? ` (${c.reason})` : ''}${c.address ? `, as ${c.address}` : ''}`))
  if (p.link) lines.push('', `In Search Console, where a person can ask for it to be indexed: ${p.link}`)
  return lines.join('\n')
}

export function formatSitemaps(a: Sitemaps): string {
  if (a.sitemaps.length === 0) return [...notes(a.notes), a.checked ? 'Search Console lists no sitemaps for this site.' : 'No sitemaps are known yet.'].join('\n')
  return [
    ...notes(a.notes),
    ...a.sitemaps.map((s) => {
      const holds = s.holds === null ? 'what it holds is not known' : `holds ${count(s.holds)}: ${orUnknown(s.indexed)} indexed, ${orUnknown(s.not_indexed)} not indexed, ${orUnknown(s.unknown)} not known${s.away ? `, ${count(s.away)} not in the site’s pages` : ''}`
      return `- ${s.address} [${s.id}]${s.index ? ' (an index of sitemaps)' : ''}: ${holds}. Google: ${count(s.errors)} errors, ${count(s.warnings)} warnings, last read ${day(s.downloaded)}${s.error ? `. The last time it couldn’t be read here: ${s.error}` : ''}`
    }),
  ].join('\n')
}

function vitals(v: VitalsFigures): string {
  const rated = (value: string | null, rating: string) => (value === null ? 'none' : `${value} (${rating === 'improve' ? 'needs improvement' : rating})`)
  if (v.lcp === null && v.inp === null && v.cls === null) return STATE_NAMES[v.state] ?? v.state
  return `${STATE_NAMES[v.state] ?? v.state}; LCP ${rated(v.lcp === null ? null : `${count(v.lcp)} ms`, v.ratings.lcp)}, INP ${rated(v.inp === null ? null : `${count(v.inp)} ms`, v.ratings.inp)}, CLS ${rated(v.cls === null ? null : String(v.cls), v.ratings.cls)}`
}

export function formatVitals(a: VitalsStanding): string {
  const lines = [...notes(a.notes)]
  for (const device of DEVICES) {
    const v = a[device]
    lines.push('', `${device === 'phone' ? 'Phones' : 'Desktops'}, all of ${a.origin}${v.last_day ? `, 28 days to ${v.last_day}` : ''}: ${vitals(v)}`)
    lines.push(...STATES.filter((s) => v.pages[s] > 0).map((s) => `- ${STATE_NAMES[s]}: ${count(v.pages[s])} pages${v.clicks ? `, ${count(v.clicks[s])} clicks` : ''}`))
  }
  return lines.join('\n').trim()
}

export function formatVitalsPages(a: VitalsPages, from = 0): string {
  return [...notes(a.notes), ...part(a.rows.length, a.total_rows, from), ...a.rows.map((p) => `- ${p.address}: ${vitals(p)}${clicks(p.clicks)}`), ...more(a.rows.length, a.total_rows, from)].join('\n')
}

export function formatVitalsPage(p: VitalsPage): string {
  return [
    `${p.address}${clicks(p.clicks)}`,
    ...notes(p.notes),
    ...DEVICES.map((d) => `${d === 'phone' ? 'Phones' : 'Desktops'}${p[d].last_day ? `, 28 days to ${p[d].last_day}` : ''}: ${vitals(p[d])}${p[d].history.length > 1 ? `. ${p[d].history.length} weeks of history are in the structured answer` : ''}`),
  ].join('\n')
}

export function registerIndexing(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'get_indexing',
    {
      title: 'See how many pages Google has indexed',
      description: 'How a site’s pages stand in Google’s index: how many are indexed, not indexed and not known, Google’s reasons, which kinds of page need attention, and each day’s count. Reads what Google last said of each page and never asks Google. A page that is not known is not “not indexed”.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const found = await api.indexing(site_id)
      return ok(formatIndexing(found), { ...found })
    }),
  )

  server.registerTool(
    'list_indexing_pages',
    {
      title: 'List pages by indexing',
      description: 'A site’s pages with what Google last said of each, most clicks first. Filter by status, by one of Google’s reasons, or by what needs attention, such as `dropped` for pages that fell out of the index.',
      inputSchema: z.strictObject({
        site_id: site,
        status: z.enum(['indexed', 'not-indexed', 'unknown']).optional(),
        reason: z.string().max(300).optional().describe('One of Google’s reasons in its exact words, from get_indexing'),
        need: z.enum(NEEDS).optional().describe('Only pages that need attention for this: dropped (was indexed), new-out (new, not indexed after 14 days), sitemap-out (in the sitemap, not indexed), other-address (Google shows another address), clicks-no-sitemap (has clicks, not in the sitemap), stale (not crawled for 90 days)'),
        sitemap: z.string().min(1).optional().describe('Only pages in this sitemap: its ID, from get_sitemaps'),
        q,
        sort: z.enum(['title', 'address', 'clicks', 'reason', 'crawled', 'checked', 'changed']).optional(),
        direction,
        limit,
        offset,
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, limit, ...asked }: { site_id: string } & IndexingQuestion) => {
      const found = await api.indexingPages(site_id, { ...asked, limit: limit ?? 50 })
      return ok(formatIndexedPages(found, asked.offset), { ...found })
    }),
  )

  server.registerTool(
    'get_page_indexing',
    {
      title: 'Read what Google says of a page',
      description: 'Google’s last answer for one page of a site: whether it is indexed and why not, what that means, its canonical address, rich results, and each change with its date. Google has no way to ask for an ordinary page to be indexed from here: a person does that in Search Console with the link given.',
      inputSchema: z.strictObject({ site_id: site, address }),
      annotations: READS,
    },
    guarded(async ({ site_id, address }: { site_id: string; address: string }) => {
      const found = await api.pageIndexing(site_id, address)
      return ok(formatIndexedPage(found), { ...found })
    }),
  )

  server.registerTool(
    'get_sitemaps',
    {
      title: 'List a site’s sitemaps',
      description: 'The sitemaps Search Console knows of for a site, with Google’s errors and warnings, how many addresses each holds and how many of those pages are indexed.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const found = await api.sitemaps(site_id)
      return ok(formatSitemaps(found), { ...found })
    }),
  )

  server.registerTool(
    'get_core_web_vitals',
    {
      title: 'Read Core Web Vitals',
      description: 'How fast people using Chrome found a whole site, or one page of it when `address` is given, on phones and desktops: LCP, INP, CLS and whether it passes. For the site, also how many pages and Google clicks go to pages that pass. Google has no figures for pages few people visit: say that they are not known, never that they are slow or fast.',
      inputSchema: z.strictObject({ site_id: site, address: address.optional() }),
      annotations: READS,
    },
    guarded(async ({ site_id, address }: { site_id: string; address?: string }) => {
      if (address !== undefined) {
        const page = await api.pageWebVitals(site_id, address)
        return ok(formatVitalsPage(page), { ...page })
      }
      const found = await api.webVitals(site_id)
      return ok(formatVitals(found), { ...found })
    }),
  )

  server.registerTool(
    'list_core_web_vitals',
    {
      title: 'List pages by Core Web Vitals',
      description: 'A site’s pages with their Core Web Vitals on one kind of device, most clicks first. Use `state` fails for the pages to fix, or sort by lcp, inp or cls for the slowest.',
      inputSchema: z.strictObject({
        site_id: site,
        device: z.enum(DEVICES).optional().describe('Default phone'),
        state: z.enum(STATES).optional().describe('passes, fails, unsure (not enough figures to say), none (Google has none) or unknown (not checked yet)'),
        q,
        sort: z.enum(['title', 'clicks', 'lcp', 'inp', 'cls']).optional(),
        direction,
        limit,
        offset,
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, limit, ...asked }: { site_id: string } & VitalsQuestion) => {
      const found = await api.webVitalsPages(site_id, { ...asked, limit: limit ?? 50 })
      return ok(formatVitalsPages(found, asked.offset), { ...found })
    }),
  )
}
