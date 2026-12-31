// Alerts tools: what changed on a site, as the server's fixed rules found it. Every figure and every
// caveat comes from the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { AlertDetail, AlertFigure, AlertList, AlertQuestion, AlertSummary, OpenOptimizeApi } from './api.ts'
import { guarded, ok } from './results.ts'

const LEVELS = { look: 'Needs a look', watch: 'Watch', good: 'Good news' } as const
const READS = { readOnlyHint: true, openWorldHint: false } as const
// More than this is in the structured answer.
const SHOWN = 50

const count = (n: number) => n.toLocaleString('en-US', { maximumFractionDigits: 2 })
const value = (n: number | null, unit: string) => (n === null ? (unit === 'position' ? 'not shown' : 'not known') : `${count(n)}${unit === '%' ? '%' : ''}`)

function figure(f: AlertFigure): string {
  const lower = f.unit === 'position' || f.better === 'less' ? ' (lower is better)' : ''
  // A search new in the top 10 may not have been shown at all before.
  const before = f.before !== null ? `, from ${value(f.before, f.unit)}` : f.unit === 'position' ? ', no earlier position' : ''
  return `${f.name}${lower} ${value(f.now, f.unit)}${before}`
}

function heading(a: AlertSummary): string {
  const when = [a.snoozed_until ? `snoozed until ${a.snoozed_until.slice(0, 10)}` : '', a.began ? `began ${a.began}` : a.since ? `first found in data for ${a.since}` : '', a.day ? `data to ${a.day}` : '', a.status === 'open' ? '' : `${a.status} ${a.changed.slice(0, 10)}`, a.over ? 'over' : ''].filter(Boolean).join(', ')
  return `${LEVELS[a.severity]}: ${a.title} [${a.id}], ${a.site_name}${when ? ` (${when})` : ''}`
}

export function formatAlerts(list: AlertList, status = 'open', offset = 0): string {
  const lines = list.notes.map((n) => `Note: ${n}`)
  if (list.checked) lines.push(`Checked to ${list.checked}.`)
  lines.push(Object.entries(list.counts).map(([s, n]) => `${count(n)} ${s}`).join(', ') + '.')
  if (list.alerts.length === 0) {
    lines.push(list.total > 0 ? `None from ${count(offset + 1)}: there are ${count(list.total)}.` : `No ${status} alerts match.`)
    return lines.join('\n')
  }
  const last = offset + list.alerts.length
  lines.push('', `${count(offset + 1)}–${count(last)} of ${count(list.total)}:`)
  for (const a of list.alerts) lines.push(`- ${heading(a)}`, ...[a.what, a.figures.map(figure).join('; '), `Check: ${a.check}`, a.url].filter(Boolean).map((x) => `  ${x}`))
  if (last < list.total) lines.push(`More: ask again with offset ${last}.`)
  return lines.join('\n')
}

export function formatAlert(a: AlertDetail): string {
  const lines = [heading(a), `Status: ${a.status}${a.over ? ', and over' : ''}`, `Check: ${a.check}`]
  lines.push(...a.notes.map((n) => `Note: ${n}`))
  if (a.what) lines.push(a.what)
  lines.push(...a.figures.map((f) => `- ${figure(f)}`))
  if (a.about) lines.push('', `How it is decided: ${a.about}`)
  if (a.items.length > 0) {
    lines.push('', `Behind it (${count(a.behind)}):`)
    lines.push(...a.items.slice(0, SHOWN).map((i) => `- ${i.name}${i.figures.length ? `: ${i.figures.map(figure).join('; ')}` : ''}`))
    if (a.items.length > SHOWN) lines.push(`And ${count(a.items.length - SHOWN)} more, in the structured answer.`)
  }
  if (a.series) {
    const unknown = a.series.points.filter((p) => p.value === null).length
    lines.push('', `${a.series.name} by day is in the structured answer, ${count(a.series.points.length)} days${unknown ? `, ${count(unknown)} of them not known` : ''}.`)
  }
  lines.push('', a.url)
  return lines.join('\n')
}

export function registerAlerts(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'list_alerts',
    {
      title: 'List alerts',
      description:
        'What changed on a site, or on every site: clicks or impressions that fell, pages losing clicks or rising, searches that left or reached the top 10, pages that stopped appearing, imports that stopped, and alerts people set up. ' +
        'Found by fixed rules over stored figures; open ones come most serious first. Use it to answer “what needs a look?”. ' +
        'No alerts does not mean nothing changed: read the notes, which name the checks that are off or can’t answer yet, and pass on any that matter.',
      inputSchema: z.strictObject({
        site_id: z.string().min(1).optional().describe('One site’s, by its ID from list_sites. Left out, every site’s'),
        status: z.enum(['open', 'resolved', 'dismissed', 'snoozed']).optional().describe('Default open'),
        severity: z.enum(['look', 'watch', 'good']).optional().describe('look is Needs a look, watch is Watch, good is Good news'),
        check: z.string().min(1).optional().describe('One check’s, by the `check` name in an alert'),
        limit: z.number().int().min(1).max(200).optional().describe('Default 25'),
        offset: z.number().int().min(0).optional().describe('Alerts to skip'),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, limit, ...rest }: { site_id?: string } & Omit<AlertQuestion, 'site'>) => {
      const found = await api.listAlerts({ ...rest, site: site_id, limit: limit ?? 25 })
      return ok(formatAlerts(found, rest.status, rest.offset), { ...found })
    }),
  )

  server.registerTool(
    'get_alert',
    {
      title: 'Read an alert',
      description: 'One alert in full: the pages or searches behind it with their figures, its figure by day, how the check decides, and what the figures leave out. To go deeper, ask query_search_console about the same pages and days.',
      inputSchema: z.strictObject({ id: z.string().min(1).describe('The alert ID, from list_alerts') }),
      annotations: READS,
    },
    guarded(async ({ id }: { id: string }) => {
      const alert = await api.getAlert(id)
      return ok(formatAlert(alert), { ...alert })
    }),
  )
}
