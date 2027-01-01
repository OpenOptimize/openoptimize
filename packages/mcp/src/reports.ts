// The ready-made search reports, as on the app's Reports screen. Every rule, number and caveat comes from
// the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { OpenOptimizeApi, ReportAnswer, ReportChart, ReportColumn, ReportQuestion, ReportSummary } from './api.ts'
import { guarded, ok } from './results.ts'

const READS = { readOnlyHint: true, openWorldHint: false } as const
const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD')
const site = z.string().min(1).describe('The site ID, from list_sites')

const count = (n: number) => n.toLocaleString('en-US', { maximumFractionDigits: 2 })

function value(said: number | string | null | undefined, kind: ReportColumn['kind']): string {
  if (said === null || said === undefined) return 'unknown'
  if (typeof said === 'string') return said
  if (kind === 'percent') return `${(said * 100).toFixed(1)}%`
  return kind === 'change' && said > 0 ? `+${count(said)}` : count(said)
}

export function formatReports(reports: ReportSummary[]): string {
  if (reports.length === 0) return 'No reports.'
  const lines: string[] = []
  for (const r of reports) {
    lines.push(`- ${r.title} [${r.key}]: ${r.about}.${r.dates ? '' : ' Takes no dates.'}${r.chart ? ' Has a chart.' : ''}`)
    for (const s of r.settings) {
      const takes = s.kind === 'choice' ? s.options.map((o) => `${o.value} (${o.label})`).join(', ') : `${count(s.least ?? 0)} to ${count(s.most ?? 0)}`
      lines.push(`  - ${s.name}: ${s.label}. ${takes}. Default ${s.default}.${s.help ? ` ${s.help}` : ''}`)
    }
  }
  return lines.join('\n')
}

function drawn(chart: ReportChart): string[] {
  if (chart.kind === 'stack') {
    return [`${chart.title}, by ${chart.parts.join(' | ')}:`, ...chart.steps.map((s) => `- ${s.start} to ${s.end}: ${s.values ? s.values.map(count).join(' | ') : 'too many days missing'}${s.part && s.values ? ' (some days missing)' : ''}`)]
  }
  const start = Date.parse(`${chart.start}T00:00:00Z`)
  const at = (n: number) => new Date(start + n * 86_400_000).toISOString().slice(0, 10)
  return [`${chart.title} each day:`, ...chart.values.map((v, n) => `- ${at(n)}: ${v === null ? 'missing' : count(v)}`)]
}

export function formatReport(a: ReportAnswer, offset = 0): string {
  const dates = a.start ? `${a.start} to ${a.end}${a.compared_with ? `, compared with ${a.compared_with.start} to ${a.compared_with.end}` : ''}` : a.over
  const { value: headline, label, sentence } = a.headline
  const lines = [`${a.title}${dates ? ` (${dates})` : ''}: ${[headline === null ? '' : `${count(headline)} ${label}.`, sentence].filter(Boolean).join(' ')}`]
  // First, so they are read before the numbers they are about.
  lines.push(...a.notes.map((n) => `Note: ${n}`), ...a.how.map((h) => `How: ${h}`))
  const told = a.columns.filter((c) => c.help)
  if (a.rows.length > 0 && told.length > 0) lines.push(...told.map((c) => `Column ${c.key}: ${c.label}. ${c.help}`))
  if (a.chart) lines.push('', ...drawn(a.chart))
  if (a.rows.length > 0) {
    const last = offset + a.rows.length
    lines.push('', `${a.rows_are === 'page' ? 'Pages' : 'Searches'} ${count(offset + 1)}–${count(last)} of ${count(a.total_rows)}:`)
    for (const r of a.rows) {
      const page = r.page && r.page !== r.name ? ` | ${r.page}` : ''
      lines.push(`- ${r.name}${page}: ${a.columns.map((c) => `${c.label} ${value(r.values[c.key], c.kind)}`).join(', ')}.${r.why ? ` ${r.why}` : ''}`)
    }
    if (last < a.total_rows) lines.push(`More: ask again with offset ${last}.`)
  } else {
    lines.push(a.total_rows > 0 ? `No rows from ${count(offset + 1)}: there are ${count(a.total_rows)}.` : 'Nothing is in this report.')
  }
  return lines.join('\n')
}

export function registerReports(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'list_reports',
    {
      title: 'List search reports',
      description:
        'The ready-made reports on a site’s Search Console figures and the settings each takes: searches close to the top, low CTR for its position, pages losing clicks or rising, pages competing for one search, new and lost searches and pages, searches by position, days and weekdays, pages by month, and rank tracking.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const reports = await api.listReports(site_id)
      return ok(formatReports(reports), { reports })
    }),
  )

  server.registerTool(
    'run_report',
    {
      title: 'Run a search report',
      description:
        'Runs one of the reports from list_reports, with the same figures as the app: its headline, then the searches or pages behind it, each with why it is there and the page to work on. ' +
        'Use it before query_search_console when a report fits, as its rules already allow for missing days, small numbers and seasons. It reads stored data and never calls Google. ' +
        'Read the notes in the answer and pass on any that matter. Unknown is never 0.',
      inputSchema: z.strictObject({
        site_id: site,
        report: z.string().min(1).describe('The report’s key, from list_reports, such as losing-clicks'),
        settings: z.record(z.string(), z.union([z.number(), z.string()])).optional().describe('Settings to change, by name, from list_reports'),
        start: day.optional().describe('First day, YYYY-MM-DD (default 28 days up to `end`). Not for a report that takes no dates'),
        end: day.optional().describe('Last day, YYYY-MM-DD (default the newest final day)'),
        search: z.string().max(300).optional().describe('Only rows with this in the search or address'),
        sort: z.string().optional().describe('A column’s key, or name. Default: the report’s own order'),
        descending: z.boolean().optional(),
        limit: z.number().int().min(1).max(1000).optional().describe('Rows to return (default 25)'),
        offset: z.number().int().min(0).optional().describe('Rows to skip'),
        chart: z.boolean().optional().describe('Also give the figures over time, for a report that has a chart. This can be over 480 lines'),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, report, limit, ...question }: { site_id: string; report: string } & ReportQuestion) => {
      const found = await api.runReport(site_id, report, { ...question, limit: limit ?? 25 })
      return ok(formatReport(found, question.offset), { ...found })
    }),
  )
}
