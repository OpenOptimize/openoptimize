// The reports people built on a site, and the links that share it. Every number and every note
// comes from the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { OpenOptimizeApi, SiteReportAnswer, SiteReportSaid, SiteReportRow, SharedLink } from './api.ts'
import { guarded, ok } from './results.ts'

const READS = { readOnlyHint: true, openWorldHint: false } as const
const site = z.string().min(1).describe('The site ID, from list_sites')

type Numbers = NonNullable<SiteReportAnswer['now']>

const day = (time: string) => time.slice(0, 10)
const count = (n: number) => n.toLocaleString('en-US')

/** Only those a report has. One that isn't known is said to be, never given as 0. */
function numbers(n: Numbers | null | undefined): string {
  if (!n) return 'not known'
  const said: string[] = []
  if (n.clicks !== undefined) said.push(n.clicks === null ? 'clicks not known' : `${count(n.clicks)} clicks`)
  if (n.impressions !== undefined) said.push(n.impressions === null ? 'impressions not known' : `${count(n.impressions)} impressions`)
  if (n.ctr !== undefined) said.push(n.ctr === null ? 'CTR not known' : `CTR ${(n.ctr * 100).toFixed(1)}%`)
  if (n.position !== undefined) said.push(n.position === null ? 'position not known' : `position ${n.position.toFixed(1)}`)
  return said.join(', ')
}

function section(part: SiteReportSaid['sections'][number], compared: boolean): string[] {
  const lines = ['', `## ${part.heading}`]
  if (part.text) lines.push(part.text)
  const answer = part.answer
  if (!answer) return lines
  // First, so they are read before the numbers they are about.
  lines.push(...answer.notes.map((note) => `Note: ${note}`))
  const against = (before: Numbers | null | undefined) => (compared ? ` (before: ${numbers(before)})` : '')
  if (answer.now !== undefined) lines.push(`${numbers(answer.now)}${against(answer.before)}`)
  for (const row of answer.rows ?? []) {
    if (row.address !== undefined) lines.push(`- ${row.day}: ${row.title} (${row.address})${row.updated ? ', updated' : ''}`)
    else lines.push(`- ${row.title ? `${row.title} | ` : ''}${row.name}: ${numbers(row.now)}${against(row.before)}`)
  }
  if (answer.rows && (answer.total ?? 0) > answer.rows.length) lines.push(`These are ${count(answer.rows.length)} of ${count(answer.total!)}.`)
  return lines
}

export function formatSiteReport(r: SiteReportSaid): string {
  const lines = [`# ${r.title}`, `${r.site}, ${r.home}`]
  if (r.period) lines.push(`${r.period.start} to ${r.period.end}${r.compared_with ? `, compared with ${r.compared_with.start} to ${r.compared_with.end}` : ''}`)
  else lines.push('There are no figures for its dates.')
  const only = [r.source, r.country && `country ${r.country}`, r.device && `device ${r.device}`].filter(Boolean)
  lines.push(`Search: ${only.join(', ')}${r.filtered ? '. ONLY SOME of the site’s pages or searches' : ''}`)
  if (r.fixed && r.kept_at) lines.push(`Fixed: the figures are as they were on ${day(r.kept_at)}.`)
  return [...lines, ...r.sections.flatMap((part) => section(part, r.compared_with !== null))].join('\n')
}

const formatSiteReports = (reports: SiteReportRow[]) =>
  reports.map((r) => `- ${r.title} [${r.id}]: ${r.fixed && r.kept_at ? `figures as they were on ${day(r.kept_at)}` : 'follows the dates'}`).join('\n') || 'This site has no reports. They are built in the app, from Share on a site’s screens.'

const formatLinks = (links: SharedLink[]) =>
  links
    .map((l) => {
      const said = [l.report_id ? `a report [${l.report_id}]` : 'figures', l.open ? 'open' : 'ended', l.has_password && 'with a password', l.open && l.ends && `ends ${day(l.ends)}`, l.last_used ? `last opened ${day(l.last_used)}` : 'never opened']
      return `- ${l.name || 'No name'}: ${said.filter(Boolean).join(', ')}`
    })
    .join('\n') || 'Nothing of this site is shared with a link.'

export function registerSharing(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'list_site_reports',
    {
      title: 'List the reports built on a site',
      description: 'List the reports people built in the app on a site, the last changed first, and whether each keeps its figures or follows the dates. For the ready-made search reports, use list_reports.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const reports = await api.listSiteReports(site_id)
      return ok(formatSiteReports(reports), { reports })
    }),
  )

  server.registerTool(
    'read_site_report',
    {
      title: 'Read a report someone built',
      description:
        'Read what a report says, section by section: notes people wrote, headline figures, and lists such as top pages and what rose or fell. ' +
        'The figures are the ones anyone with a link to it sees. Pass on any note that matters. For anything it doesn’t cover, use query_search_console.',
      inputSchema: z.strictObject({ id: z.string().min(1).describe('The report ID, from list_site_reports') }),
      annotations: READS,
    },
    guarded(async ({ id }: { id: string }) => {
      const report = await api.readSiteReport(id)
      return ok(formatSiteReport(report), { ...report })
    }),
  )

  server.registerTool(
    'list_shared_links',
    {
      title: 'List the links that share a site',
      description: 'List every link that lets someone without an account see a site’s figures or a report: who it is for, whether it still opens, and when it was last opened. The links’ addresses are not given: they are in the app, under Shared links.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const links = await api.listSharedLinks(site_id)
      return ok(formatLinks(links), { links })
    }),
  )
}
