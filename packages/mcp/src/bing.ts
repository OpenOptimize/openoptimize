// The Bing tool: a site's stored figures through the public API. Every number and every caveat
// comes from the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { BingAnswer, BingQuestion, OpenOptimizeApi } from './api.ts'
import { guarded, ok } from './results.ts'

const WHAT = ['totals', 'queries', 'pages', 'crawl', 'issues', 'links'] as const
const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD')

export function formatBing(a: BingAnswer, what: string, offset = 0): string {
  const dates = a.start && a.end ? `, ${a.start} to ${a.end}` : ''
  const lines = [`Bing ${what} for ${a.url}${dates}.`, ...a.notes.map((n) => `Note: ${n}`)]
  if (a.rows.length === 0) return [...lines, a.total_rows ? 'No rows from that offset.' : 'Nothing is stored for this.'].join('\n')
  const last = offset + a.rows.length
  lines.push('', `Rows ${offset + 1}–${last} of ${a.total_rows}:`)
  for (const row of a.rows) {
    const { name, ctr, issues, ...figures } = row
    const parts = Object.entries(figures).flatMap(([key, value]) => (value === null || value === undefined ? [] : [`${key.replace('_', ' ')} ${value}`]))
    if (ctr !== null && ctr !== undefined) parts.push(`CTR ${(ctr * 100).toFixed(1)}%`)
    lines.push(`- ${name}: ${[...parts, ...(issues ?? [])].join(', ')}`)
  }
  if (last < a.total_rows) lines.push(`More: ask again with offset ${last}.`)
  return lines.join('\n')
}

export function registerBing(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'get_bing_data',
    {
      title: 'Read Bing figures',
      description:
        'A site’s stored Bing Webmaster Tools figures: totals by date, queries, pages, crawling by date, addresses with crawl problems, or pages other sites link to. ' +
        'Never add Bing figures or positions to Google’s. Read the notes and pass on any that matter.',
      inputSchema: z.strictObject({
        site_id: z.string().min(1).describe('The site ID, from list_sites'),
        what: z.enum(WHAT).optional().describe('Default totals'),
        start: day.optional().describe('First day, for totals, queries and pages (default 28 days up to `end`)'),
        end: day.optional().describe('Last day (default the newest Bing gave)'),
        limit: z.number().int().min(1).max(1000).optional(),
        offset: z.number().int().min(0).optional(),
      }),
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async ({ site_id, ...question }: { site_id: string } & BingQuestion) => {
      const found = await api.bingData(site_id, question)
      return ok(formatBing(found, question.what ?? 'totals', question.offset), { ...found })
    }),
  )
}
