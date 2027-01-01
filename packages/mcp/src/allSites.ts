// Sites side by side through the public API: how each did, what needs attention, what changed across
// them, and moves. Every number and every caveat comes from the server.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { AcrossSites, AllSites, LeftOut, OpenOptimizeApi, GroupOfSites, SiteMove, SiteMoveReport, SiteRef, SitesAttention } from './api.ts'
import { guarded, ok } from './results.ts'
import { count, day, figures, READS } from './searchConsole.ts'

const group = z.string().min(1).optional().describe('Only the sites of this group: its ID, from list_groups_of_sites')
const start = day.optional().describe('First day, YYYY-MM-DD, with `end`. Leave both out for the newest 28 days')
const end = day.optional().describe('Last day, YYYY-MM-DD')
const page = z.number().int().min(1).optional().describe('Page of results (default 1)')

const names = (sites: SiteRef[]) => sites.map((s) => s.name).join(', ')
const site = (s: SiteRef) => `${s.name} [${s.id}]`
const known = (n: number | null) => (n === null ? 'unknown' : count(n))
const noted = (notes: string[]) => notes.map((n) => `Note: ${n}`)
const leftOut = (left: LeftOut[]) => (left.length ? [`Left out: ${left.map((l) => `${l.name} (${l.said})`).join('; ')}`] : [])
const days = (a: Pick<AllSites, 'start' | 'end' | 'compared_with'>) =>
  a.start ? `${a.start} to ${a.end}${a.compared_with ? `, compared with ${a.compared_with.start} to ${a.compared_with.end}` : ''}` : 'No site has figures yet'
const more = (a: { total_rows: number; page: number; page_size: number }) => (a.page * a.page_size < a.total_rows ? [`More: ask again with page ${a.page + 1} (${count(a.total_rows)} in all).`] : [])

export function formatAllSites(a: AllSites): string {
  const lines = [`Google web search, ${days(a)}.`, ...noted(a.notes)]
  if (a.total) {
    lines.push(`Total of ${names(a.total.counted) || 'no sites'}${a.total.partial ? ' (SHORT: some days are missing or cut short)' : ''}: ${a.total.figures ? figures(a.total.figures) : 'unknown'}`, ...leftOut(a.total.left_out))
  }
  lines.push(...a.sites.map((s) => `- ${site(s)}${s.partial ? ' (can be too low)' : ''}: ${s.figures ? figures(s.figures) : 'no figures'}${s.why ? `. ${s.why}` : ''}`))
  if (a.sites.length === 0) lines.push('No site has a Search Console property.')
  return lines.join('\n')
}

export function formatAttention(a: SitesAttention): string {
  const cause = { shown: 'shown less often in Google', clicked: 'clicked less often when shown', both: 'shown less often, and clicked less often when shown' }
  const lines = noted(a.notes)
  for (const s of a.stopped) lines.push(`- Figures stopped for ${s.sites.map(site).join(', ')}: ${s.why}`)
  for (const f of a.falls) {
    const season = f.lost_last_year_percent === null ? 'last year isn’t known' : f.lost_last_year_percent > 0 ? `${count(f.beyond_the_season)} more than the season explains, as it lost ${f.lost_last_year_percent}% at this time last year` : 'it lost none at this time last year'
    lines.push(`- ${site(f)} lost ${count(f.clicks_lost)} clicks (${season}), ${f.start} to ${f.end} against ${f.compared_with.start} to ${f.compared_with.end}: ${cause[f.cause]}.${f.page ? ` Most from ${f.page.address}, ${count(f.page.clicks)}.` : ''}`)
  }
  if (!a.stopped.length && !a.falls.length) lines.push('Nothing needs attention.')
  if (a.seasonal.length) lines.push(`Fell at this time last year too, and by little more now: ${names(a.seasonal)}`)
  return lines.join('\n')
}

export function formatAcross(a: AcrossSites): string {
  const lines = [`${days(a)}. Counted: ${names(a.counted) || 'no sites'}.`, ...leftOut(a.left_out), ...noted(a.notes)]
  const parts = (sites: AcrossSites['changed'][number]['sites']) => sites.map((s) => `  - ${site(s)}: ${figures(s.figures)}`)
  for (const row of a.changed) lines.push(`- ${row.name}: ${count(row.clicks)} clicks, was ${count(row.previous)}`, ...parts(row.sites))
  for (const row of a.competing) lines.push(`- ${row.query} (${row.country}): ${count(row.clicks)} clicks, ${count(row.impressions)} impressions`, ...parts(row.sites))
  if (!a.changed.length && !a.competing.length) lines.push('Nothing matches.')
  return [...lines, ...more(a)].join('\n')
}

export function formatGroups(groups: GroupOfSites[]): string {
  if (groups.length === 0) return 'No groups. They are made in the app, on All sites.'
  return groups.map((g) => `- ${g.name} [${g.id}]${g.shared ? '' : ' (private)'}: ${names(g.sites) || 'no sites'}`).join('\n')
}

const moved = (m: SiteMove) => `${m.old.name} moved to ${m.new.name} on ${m.moved_on}`

export function formatMove(m: SiteMoveReport): string {
  const lines = [`${moved(m)}.`, ...noted(m.notes)]
  if (m.now && m.before) {
    lines.push(`Old site before the move, ${m.before.start} to ${m.before.end}: ${known(m.clicks_before)} clicks.`, `Since, ${m.now.start} to ${m.now.end}: old site ${known(m.clicks_old)}, new site ${known(m.clicks_new)}.`)
    if (m.change_last_year_percent !== null) lines.push(`Both changed ${m.change_last_year_percent}% between the same dates a year before.`)
  } else {
    lines.push('There are no figures from after the move yet.')
  }
  const states = Object.entries(m.pages_by_state)
  if (states.length) lines.push(`Old pages: ${states.map(([state, n]) => `${count(n)} ${state}`).join(', ')}.`)
  for (const p of m.pages) lines.push(`- ${p.old.join(', ')} → ${p.new ?? 'no new page'} (${p.state}): ${count(p.clicks_before)} clicks before, now ${known(p.clicks_old_now)} old and ${known(p.clicks_new_now)} new`)
  return [...lines, ...more(m)].join('\n')
}

export function registerAllSites(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'list_groups_of_sites',
    {
      title: 'List groups of sites',
      description: 'List the groups the workspace’s sites are in, by client, brand or anything else, with their IDs and sites. Use an ID as `group` in the other tools about several sites.',
      inputSchema: z.strictObject({}),
      annotations: READS,
    },
    guarded(async () => {
      const groups = await api.groupsOfSites()
      return ok(formatGroups(groups), { groups })
    }),
  )

  server.registerTool(
    'compare_sites',
    {
      title: 'Compare sites',
      description:
        'Google web search clicks, impressions, CTR and position of every site over the same dates, and how each changed. With a `group`, its total too. ' +
        'Never add sites up yourself, as two can cover the same pages: ask for a group. Pass on why a site has no change or is left out.',
      inputSchema: z.strictObject({ start, end, compare: z.enum(['previous', 'last_year', 'none']).optional().describe('Default previous: the same number of days just before. last_year is 364 days earlier'), group }),
      annotations: READS,
    },
    guarded(async (asked: { start?: string; end?: string; compare?: string; group?: string }) => {
      const found = await api.allSites(asked)
      return ok(formatAllSites(found), { ...found })
    }),
  )

  server.registerTool(
    'sites_needing_attention',
    {
      title: 'See which sites need attention',
      description: 'Where to look first with many sites: those whose figures stopped coming in, and those that lost many clicks over their newest 28 days beyond what they lost at this time last year, worst first, with why and the page that lost most.',
      inputSchema: z.strictObject({ group }),
      annotations: READS,
    },
    guarded(async (asked: { group?: string }) => {
      const found = await api.sitesAttention(asked)
      return ok(formatAttention(found), { ...found })
    }),
  )

  server.registerTool(
    'changes_across_sites',
    {
      title: 'See what rose and fell across sites',
      description:
        'The searches or pages whose clicks fell or rose most over all sites taken together, or a group, with each site’s part. ' +
        '`competing` gives searches where two or more of the sites are both shown a lot in one country, so they may be in each other’s way. For one site use find_declining_pages.',
      inputSchema: z.strictObject({
        what: z.enum(['searches', 'pages', 'competing']).optional().describe('Default searches'),
        way: z.enum(['fell', 'rose']).optional().describe('Default fell. Not used for competing'),
        contains: z.string().max(200).optional().describe('Only searches or addresses with this text'),
        start,
        end,
        compare: z.enum(['previous', 'last_year']).optional().describe('Default previous'),
        group,
        page,
      }),
      annotations: READS,
    },
    guarded(async (asked: Record<string, string | number | undefined>) => {
      const found = await api.acrossSites(asked)
      return ok(formatAcross(found), { ...found })
    }),
  )

  server.registerTool(
    'check_site_move',
    {
      title: 'See how a site move went',
      description:
        'For a site that moved to a new address: clicks of the old and new site since beside those before, and the old pages that haven’t come across, most clicks lost first. ' +
        'Without `move_id` it lists the moves there are, which are added in the app.',
      inputSchema: z.strictObject({ move_id: z.string().min(1).optional().describe('From this tool without it'), show: z.enum(['left', 'all']).optional().describe('Default left: only pages not across yet'), page }),
      annotations: READS,
    },
    guarded(async ({ move_id, ...asked }: { move_id?: string; show?: string; page?: number }) => {
      if (move_id) {
        const found = await api.siteMove(move_id, asked)
        return ok(formatMove(found), { ...found })
      }
      const moves = await api.siteMoves()
      return ok(moves.length ? moves.map((m) => `- ${moved(m)} [${m.id}]`).join('\n') : 'No moves. They are added in the app, on All sites.', { moves })
    }),
  )
}
