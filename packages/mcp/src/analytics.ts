// Google Analytics tools: a site's stored figures through the public API. Every number and every
// caveat comes from the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { AnalyticsAnswer, AnalyticsQuestion, MissingAnswer, MissingQuestion, OpenOptimizeApi, VisitFigures } from './api.ts'
import { guarded, ok } from './results.ts'

const WHAT = ['dates', 'channels', 'sources', 'ai', 'pages', 'countries', 'devices', 'events'] as const
const ONLY = ['channel', 'source', 'ai', 'country', 'device', 'event'] as const
const SORTS = ['name', 'sessions', 'new_people', 'engagement', 'key_events', 'revenue'] as const

const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD')
const shared = {
  site_id: z.string().min(1).describe('The site ID, from list_sites'),
  start: day.optional().describe('First day, YYYY-MM-DD (default 28 days up to `end`)'),
  end: day.optional().describe('Last day, YYYY-MM-DD (default the newest finished day)'),
  compare: z.enum(['previous', 'last_year']).optional().describe('Compare with the same number of days just before, or 364 days earlier'),
  q: z.string().optional().describe('Only rows whose name has all of these words'),
  limit: z.number().int().min(1).max(1000).optional().describe('Default 100'),
  offset: z.number().int().min(0).optional(),
}
const READS = { readOnlyHint: true, openWorldHint: false } as const

const count = (n: number) => n.toLocaleString('en-US')

function figures(f: VisitFigures, currency: string): string {
  const said = [
    f.sessions !== null && `${count(f.sessions)} sessions`,
    f.new_people !== null && `${count(f.new_people)} new people`,
    f.engagement !== null && `${(f.engagement * 100).toFixed(1)}% engaged`,
    f.time !== null && `${f.time} s each`,
    f.key_events !== null && `${count(f.key_events)} key events`,
    // Unknown is said: left out, it would be taken for nothing earned.
    f.sessions !== null && `revenue ${f.revenue === null ? 'unknown' : `${count(f.revenue)}${currency && ` ${currency}`}`}`,
  ].filter(Boolean)
  return said.join(', ') || 'unknown'
}

const compared = (now: VisitFigures, before: VisitFigures | null, currency: string) => `${figures(now, currency)}${before ? ` (before: ${figures(before, currency)})` : ''}`

const heading = (what: string, a: { start: string; end: string; compared_with: { start: string; end: string } | null; notes: string[] }) => [
  `${what}, ${a.start} to ${a.end}${a.compared_with ? `, compared with ${a.compared_with.start} to ${a.compared_with.end}` : ''}.`,
  // First, so they are read before the numbers they are about.
  ...a.notes.map((n) => `Note: ${n}`),
]

function listed(rows: string[], total: number, offset: number): string[] {
  if (rows.length === 0) return [total ? `No rows from ${count(offset + 1)}: there are ${count(total)}.` : 'No rows.']
  const last = offset + rows.length
  return ['', `Rows ${count(offset + 1)}–${count(last)} of ${count(total)}:`, ...rows, ...(last < total ? [`More: ask again with offset ${last}.`] : [])]
}

export function formatAnalytics(a: AnalyticsAnswer, what: string, offset = 0): string {
  const rows = a.rows.map((r) => `- ${r.name || '(not set)'}: ${compared(r.now, r.before, a.currency)}`)
  return [...heading(`Google Analytics by ${what}`, a), `Total: ${compared(a.total, a.total_before, a.currency)}`, ...listed(rows, a.total_rows, offset)].join('\n')
}

export function formatMissing(a: MissingAnswer, offset = 0): string {
  const rows = a.rows.map((r) => {
    const from = r.came_from.map((c) => `${c.source || 'unknown'} ${count(c.views)}`).join(', ')
    const parts = [
      `${count(r.views)} views${r.before === null ? '' : ` (before: ${count(r.before)})`}`,
      from && `from ${from}`,
      r.likely_made_up && 'likely made up by an AI tool',
      r.was_a_page && 'the site has had a page here',
      r.closest_page ? `closest page ${r.closest_page}` : 'no similar page',
    ]
    return `- ${r.address}: ${parts.filter(Boolean).join('; ')}`
  })
  return [...heading('Missing pages people landed on', a), ...listed(rows, a.total_rows, offset)].join('\n')
}

export function registerAnalytics(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'get_analytics_data',
    {
      title: 'Read Google Analytics figures',
      description:
        'A site’s stored Google Analytics figures: sessions, new people, engagement, key events and revenue, split by date, channel, source, AI tool, landing page, country, device or key event. ' +
        'These are visits from everywhere, not only search, and Google never says which search a visit or key event came from. Never add or match them to Search Console clicks. Read the notes and pass on any that matter.',
      inputSchema: z.strictObject({
        ...shared,
        what: z.enum(WHAT).optional().describe('What to split by (default dates)'),
        only: z.enum(ONLY).optional().describe('Count only the visits of one row of a list. Then split by pages or dates'),
        value: z.string().optional().describe('That row’s name, as its list gives it. For ai, leave it out for every AI tool together'),
        page: z.string().optional().describe('Count only visits that began on this page’s address'),
        sort: z.enum(SORTS).optional(),
        descending: z.boolean().optional(),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, ...question }: { site_id: string } & AnalyticsQuestion) => {
      const found = await api.analyticsData(site_id, question)
      return ok(formatAnalytics(found, question.what ?? 'dates', question.offset), { ...found })
    }),
  )
  server.registerTool(
    'find_missing_pages',
    {
      title: 'Find missing pages people land on',
      description:
        'Addresses people opened that a site has no page at, from Google Analytics, most viewed first: where they came from, which an AI tool likely made up, and the site’s page with the most similar address. ' +
        'The closest page is a suggestion to check before redirecting. Nothing is changed.',
      inputSchema: z.strictObject(shared),
      annotations: READS,
    },
    guarded(async ({ site_id, ...question }: { site_id: string } & MissingQuestion) => {
      const found = await api.missingPages(site_id, question)
      return ok(formatMissing(found, question.offset), { ...found })
    }),
  )
}
