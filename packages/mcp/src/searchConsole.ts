// Search Console tools: a site's stored figures through the public API. Every number and every
// caveat comes from the server; the named reports here are only fixed questions to it.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { BrandSplit, GroupFigures, AnonymizedQueries, OpenOptimizeApi, SearchAnswer, SearchFigures, SearchPeriod, SearchQuestion, SearchRow, SearchSources, SiteGroups, SiteSummary } from './api.ts'
import { guarded, ok } from './results.ts'

const SOURCES = ['web', 'web-ai', 'multimodal', 'multimodal-ai', 'image', 'video', 'news', 'discover', 'discover-ai', 'google-news'] as const
const DIMENSIONS = ['day', 'week', 'month', 'hour', 'page', 'query', 'country', 'device', 'appearance', 'brand'] as const
const FILTERED = ['page', 'query', 'country', 'device', 'appearance', 'brand'] as const
const OPERATORS = ['equals', 'not_equals', 'contains', 'not_contains', 'starts_with', 'not_starts_with', 'matches', 'not_matches'] as const
const METRICS = ['clicks', 'impressions', 'ctr', 'position', 'clicks_change', 'impressions_change', 'position_change'] as const

// Every object here is strict. A field an agent misspelled would otherwise be dropped, and the figures
// would answer another question than the one it asked.
export const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD')
const site = z.string().min(1).describe('The site ID, from list_sites')
const source = z.enum(SOURCES).optional().describe('Which kind of search (default web). Those ending -ai are Google’s AI features, already counted in the kind they are named for')
const start = day.optional().describe('First day, YYYY-MM-DD (default 28 days up to `end`)')
const end = day.optional().describe('Last day, YYYY-MM-DD (default the newest final day)')
const compare = z
  .union([z.enum(['previous', 'last_year']), z.strictObject({ start: day, end: day })])
  .optional()
  .describe('Compare with the same number of days just before (previous), 364 days earlier (last_year), or your own dates')
const filters = z
  .array(z.strictObject({ dimension: z.enum(FILTERED), operator: z.enum(OPERATORS).optional(), values: z.array(z.string().min(1)).min(1).max(1000) }))
  .max(20)
  .optional()
  .describe('All must hold. Any one of `values` is enough, or none of them for a not_ operator. `matches` takes a regular expression. Countries are three letters (aus), devices mobile, desktop or tablet, brand branded or non_branded')

const condition = z.strictObject({
  on: z.enum(['query', 'query_is', 'query_words', 'branded', 'query_group', 'address', 'page_group', 'tag', 'country', 'device']),
  operator: z.enum(['contains', 'not_contains', 'starts_with', 'not_starts_with', 'ends_with', 'not_ends_with', 'matches', 'not_matches', 'is', 'is_not', 'in', 'not_in', 'at_least', 'at_most', 'between']),
  value: z.union([z.string(), z.number()]).optional(),
  to: z.number().optional(),
  values: z.array(z.string()).optional(),
})
const inner = z.union([condition, z.strictObject({ all: z.array(condition).min(1) }), z.strictObject({ any: z.array(condition).min(1) })])
const where = z
  .union([z.array(inner), z.strictObject({ all: z.array(inner) }), z.strictObject({ any: z.array(inner).min(1) })])
  .optional()
  .describe(
    'Conditions joined by and or or, beside `filters`: a list where all must hold, or {"any": [...]}, with one more level inside. ' +
      'page_group and query_group take a group ID from list_site_groups, or "priority" for every priority. branded takes yes or no, by the site’s own brand words. ' +
      'query_words takes at_least, at_most or between. Not with property_id',
  )

// What each report of a site asks by.
const period = {
  site_id: site,
  source,
  start,
  end,
  compare: z.enum(['previous', 'last_year']).optional().describe('Compare with the same number of days just before (previous) or 364 days earlier (last_year)'),
  country: z.string().regex(/^[A-Za-z]{3}$/, 'Use three letters, such as aus').optional().describe('Three letters, such as aus'),
  device: z.enum(['mobile', 'desktop', 'tablet']).optional(),
}

export const READS = { readOnlyHint: true, openWorldHint: false } as const

export const count = (n: number) => n.toLocaleString('en-AU')
const signed = (n: number) => (n > 0 ? `+${count(n)}` : count(n))
const percent = (n: number | null) => (n === null ? '-' : `${(n * 100).toFixed(1)}%`)

export function figures(f: SearchFigures): string {
  const now = `${count(f.clicks)} clicks, ${count(f.impressions)} impressions, CTR ${percent(f.ctr)}, position ${f.position ?? '-'}`
  if (!f.previous || !f.change) return now
  // Up is down here, and an agent can take +4 for good news.
  const way = (n: number) => (n > 0 ? ' (worse)' : n < 0 ? ' (better)' : '')
  const moved = f.change.position === null ? '' : `, position ${signed(f.change.position)}${way(f.change.position)}`
  return `${now} (before: ${count(f.previous.clicks)} clicks, ${count(f.previous.impressions)} impressions; change: clicks ${signed(f.change.clicks)}, impressions ${signed(f.change.impressions)}${moved})`
}

const named = (row: SearchRow) => DIMENSIONS.flatMap((d) => (row[d] === undefined ? [] : [row[d]])).join(' | ')

export function formatAnswer(a: SearchAnswer, offset = 0): string {
  const against = a.compared_with ? `, compared with ${a.compared_with.start} to ${a.compared_with.end}` : ''
  const lines = [`${a.source}, ${a.start} to ${a.end}${against}. ${a.final ? 'Final figures' : 'NOT FINAL: these can still change'}, counted by ${a.counted}.`]
  // First, so they are read before the numbers they are about.
  lines.push(...a.notes.map((n) => `Note: ${n}`))
  if (a.whole) lines.push(`Total for these days${a.whole.partial ? ' (SHORT: see the notes)' : ''}, counted by ${a.whole.counted}: ${figures(a.whole)}`)
  if (a.matched) lines.push(`${a.whole ? 'All that matches' : a.final && a.partial ? 'Total (SHORT: see the notes)' : 'Total'}: ${figures(a.matched)}`)
  if (a.rows.length > 0) {
    const last = offset + a.rows.length
    lines.push('', `Rows ${count(offset + 1)}–${count(last)} of ${count(a.total_rows)}:`, ...a.rows.map((r) => `- ${named(r)}: ${figures(r)}`))
    if (last < a.total_rows) lines.push(`More: ask again with offset ${last}.`)
  } else if (a.total_rows > 0) {
    lines.push(`No rows from ${count(offset + 1)}: there are ${count(a.total_rows)}.`)
  } else if (a.final && !a.matched && !a.whole) {
    lines.push('Nothing is known of these dates: see the notes. That isn’t 0.')
  } else if (!a.matched || a.matched.impressions === 0) {
    lines.push('Nothing matches.')
  }
  return lines.join('\n')
}

export function formatSites(sites: SiteSummary[]): string {
  if (sites.length === 0) return 'No sites. They are added in the app, under Settings, Sites.'
  return sites.map((s) => `- ${s.name} [${s.id}]: ${s.home}${s.search_console ? '' : ' (no Search Console property)'}${s.crawlers ? ' (has crawler figures)' : ''}`).join('\n')
}

export function formatSources(data: SearchSources): string {
  if (data.properties.length === 0) return 'This site has no Search Console property. One is chosen in the app, under Settings, Sites.'
  const lines = ['Properties:', ...data.properties.map((p) => `- ${p.site_url} [${p.id}]: import ${p.status}${p.counts_as_site ? ', covers exactly what the site does' : ''}`)]
  if (data.sources.length === 0) return [...lines, 'Nothing has been imported yet.'].join('\n')
  for (const s of data.sources) {
    lines.push('', `${s.name} (${s.source}): ${count(s.days)} days, ${s.first} to ${s.last}`)
    for (const split of s.splits) {
      const short = split.days < s.days ? `, ${count(split.days)} days from ${split.first} to ${split.last}` : ''
      lines.push(`- ${split.dimensions.length ? split.dimensions.join(' + ') : 'totals'} (by ${split.by_page ? 'page' : 'property'}${short})`)
    }
  }
  return lines.join('\n')
}

type Dated = Pick<GroupFigures, 'source' | 'start' | 'end' | 'compared_with' | 'notes'>
// The notes first, so they are read before the numbers they are about.
const dated = (a: Dated) => [`${a.source}, ${a.start} to ${a.end}${a.compared_with ? `, compared with ${a.compared_with.start} to ${a.compared_with.end}` : ''}.`, ...a.notes.map((n) => `Note: ${n}`)]
const share = (part: number, of: number) => (of > 0 ? percent(part / of) : '-')

export function formatGroups(found: SiteGroups): string {
  const lines = found.notes.map((n) => `Note: ${n}`)
  if (found.groups.length === 0) return [...lines, 'No groups. They are made in the app, under Groups.'].join('\n')
  const by = (n: number, what: string) => (n > 0 ? `, ${count(n)} ${what} by hand` : '')
  return [...lines, ...found.groups.map((g) => `- ${g.name} [${g.id}]: ${g.kind === 'page' ? 'page' : 'keyword'} group${g.priority ? ', PRIORITY' : ''}, rules ${JSON.stringify(g.rules)}${by(g.added, 'added')}${by(g.removed, 'removed')}`)].join('\n')
}

export function formatGroupFigures(a: GroupFigures): string {
  const lines = dated(a)
  if (a.groups.length === 0) return [...lines, `No ${a.kind === 'page' ? 'page' : 'keyword'} groups. They are made in the app, under Groups.`].join('\n')
  for (const g of a.groups) {
    const size = g.count === null ? '' : ` (${count(g.count)} ${a.kind === 'page' ? 'pages' : 'searches'})`
    lines.push(`- ${g.name} [${g.id}]${g.priority ? ', PRIORITY' : ''}${size}: ${g.figures ? figures(g.figures) : `unknown. ${g.problem}`}`)
  }
  return lines.join('\n')
}

export function formatBrand(a: BrandSplit): string {
  const lines = [...dated(a), `Told apart by ${a.by === 'words' ? 'the site’s own brand words' : 'Google'}.`]
  if (!a.branded || !a.other) return [...lines, `No split: ${a.why}`].join('\n')
  lines.push(`Branded: ${figures(a.branded)}`, `Not branded: ${figures(a.other)}`)
  if (a.neither) lines.push(`On neither side: ${count(a.neither.clicks)} clicks, ${count(a.neither.impressions)} impressions`)
  return lines.join('\n')
}

export function formatAnonymized(a: AnonymizedQueries): string {
  const lines = dated(a)
  if (!a.total) return [...lines, `Can’t be measured: ${a.why}`].join('\n')
  const said = (h: NonNullable<AnonymizedQueries['total']>) =>
    `${count(h.anonymized_clicks)} of ${count(h.clicks)} clicks anonymized (${share(h.anonymized_clicks, h.clicks)}), ${count(h.anonymized_impressions)} of ${count(h.impressions)} impressions anonymized (${share(h.anonymized_impressions, h.impressions)})`
  lines.push(`In all, counted by ${a.counted}: ${said(a.total)}`)
  if (a.previous) lines.push(`Before: ${said(a.previous)}`)
  if (a.pages.length > 0) lines.push('', `Pages with the most anonymized, ${count(a.pages.length)} of ${count(a.pages_total)}:`, ...a.pages.map((p) => `- ${p.page}: ${said(p)}`))
  return lines.join('\n')
}

export function registerSearchConsole(server: McpServer, api: OpenOptimizeApi): void {
  const answer = async (id: string, question: SearchQuestion) => {
    const found = await api.querySearchConsole(id, question)
    return ok(formatAnswer(found, question.offset), { ...found })
  }

  server.registerTool(
    'list_sites',
    {
      title: 'List sites',
      description: 'List the workspace’s websites with their IDs, and whether each has Search Console data and crawler figures to ask about.',
      inputSchema: z.strictObject({}),
      annotations: READS,
    },
    guarded(async () => {
      const sites = await api.listSites()
      return ok(formatSites(sites), { sites })
    }),
  )

  server.registerTool(
    'get_search_console_data',
    {
      title: 'See what Search Console data a site has',
      description: 'What is stored for a site: its properties, and for each kind of search the first and last day and every split that can be queried. Use it before an unusual query_search_console.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const data = await api.searchConsoleData(site_id)
      return ok(formatSources(data), { ...data })
    }),
  )

  server.registerTool(
    'query_search_console',
    {
      title: 'Query Search Console',
      description:
        'Ask anything of a site’s stored Search Console figures: clicks, impressions, CTR and average position, split by any of day, week, month, hour, page, query, country, device, search appearance and branded or not, with filters and a period to compare with. ' +
        'Reads stored data, which can go back further than Google’s 16 months, and never calls Google. ' +
        'Splits leave out rare searches, so never present the sum of rows as the total: `whole` is the total. Read the notes in the answer and pass on any that matter.',
      inputSchema: z.strictObject({
        site_id: site,
        dimensions: z.array(z.enum(DIMENSIONS)).max(6).optional().describe('What to split by. Leave out for the total'),
        source,
        start,
        end,
        compare,
        filters,
        where,
        limits: z
          .array(z.strictObject({ metric: z.enum(METRICS), at_least: z.number().optional(), at_most: z.number().optional() }))
          .max(10)
          .optional()
          .describe('Only rows with figures between these. A ctr of 0.05 is 5%'),
        sort: z.enum([...METRICS, ...DIMENSIONS]).optional().describe('Default: most clicks first, or oldest first by day'),
        descending: z.boolean().optional().describe('Default true, but days, weeks, months and hours come in order'),
        limit: z.number().int().min(1).max(5000).optional().describe('Rows to return, up to 5,000 (default 50)'),
        offset: z.number().int().min(0).optional().describe('Rows to skip'),
        property_id: z.string().min(1).optional().describe('Ask for one of the site’s properties whole (from get_search_console_data) instead of the site. Not with page'),
        newest: z.boolean().optional().describe('The last few days Google is still counting, by day and page only. Never compare them with final days'),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, limit, ...question }: { site_id: string } & SearchQuestion) => answer(site_id, { ...question, limit: limit ?? 50 })),
  )

  server.registerTool(
    'find_declining_pages',
    {
      title: 'Find pages losing clicks',
      description: 'The pages that lost the most clicks between two periods, worst first: every page with at least `min_clicks_lost` fewer clicks. Compares with the period just before unless told otherwise; use last_year for seasonal sites.',
      inputSchema: z.strictObject({
        site_id: site,
        source,
        start,
        end,
        compare,
        filters,
        min_clicks_lost: z.number().int().min(1).optional().describe('Default 1'),
        limit: z.number().int().min(1).max(5000).optional().describe('Default 25'),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, min_clicks_lost, limit, compare, ...rest }: { site_id: string; min_clicks_lost?: number } & SearchQuestion) =>
      answer(site_id, {
        ...rest,
        dimensions: ['page'],
        compare: compare ?? 'previous',
        limits: [{ metric: 'clicks_change', at_most: -(min_clicks_lost ?? 1) }],
        sort: 'clicks_change',
        descending: false,
        limit: limit ?? 25,
      }),
    ),
  )

  server.registerTool(
    'find_search_opportunities',
    {
      title: 'Find searches close to the top',
      description: 'Searches a page nearly ranks well for: an average position from 4 to 20 with at least `min_impressions` impressions, most impressions first. Each row is one search and the page shown for it.',
      inputSchema: z.strictObject({
        site_id: site,
        source,
        start,
        end,
        filters,
        best_position: z.number().min(1).optional().describe('Default 4'),
        worst_position: z.number().min(1).optional().describe('Default 20'),
        min_impressions: z.number().int().min(1).optional().describe('Default 50'),
        limit: z.number().int().min(1).max(5000).optional().describe('Default 25'),
      }),
      annotations: READS,
    },
    guarded(async ({ site_id, best_position, worst_position, min_impressions, limit, ...rest }: { site_id: string; best_position?: number; worst_position?: number; min_impressions?: number } & SearchQuestion) =>
      answer(site_id, {
        ...rest,
        dimensions: ['query', 'page'],
        limits: [
          { metric: 'position', at_least: best_position ?? 4, at_most: worst_position ?? 20 },
          { metric: 'impressions', at_least: min_impressions ?? 50 },
        ],
        sort: 'impressions',
        limit: limit ?? 25,
      }),
    ),
  )

  server.registerTool(
    'list_site_groups',
    {
      title: 'List a site’s groups',
      description: 'The page groups and keyword groups people made for a site, with their IDs and rules, priorities first. Use an ID in the `where` of query_search_console to ask about one group.',
      inputSchema: z.strictObject({ site_id: site }),
      annotations: READS,
    },
    guarded(async ({ site_id }: { site_id: string }) => {
      const found = await api.siteGroups(site_id)
      return ok(formatGroups(found), { ...found })
    }),
  )

  server.registerTool(
    'get_group_figures',
    {
      title: 'See how each group did',
      description: 'Clicks, impressions, CTR and average position of every page group or keyword group of a site. Groups can overlap, so never add them up.',
      inputSchema: z.strictObject({ ...period, kind: z.enum(['page', 'query']).optional().describe('page groups (default) or keyword groups (query)') }),
      annotations: READS,
    },
    guarded(async ({ site_id, ...asked }: { site_id: string; kind?: string } & SearchPeriod) => {
      const found = await api.groupFigures(site_id, asked)
      return ok(formatGroupFigures(found), { ...found })
    }),
  )

  server.registerTool(
    'get_branded_searches',
    {
      title: 'Compare branded searches with the rest',
      description: 'Clicks and impressions of searches for the brand and of all others, told apart by the site’s own brand words or by Google.',
      inputSchema: z.strictObject({ ...period, by: z.enum(['words', 'google']).optional().describe('The site’s own brand words (default), or Google’s split') }),
      annotations: READS,
    },
    guarded(async ({ site_id, ...asked }: { site_id: string; by?: string } & SearchPeriod) => {
      const found = await api.brandSplit(site_id, asked)
      return ok(formatBrand(found), { ...found })
    }),
  )

  server.registerTool(
    'get_anonymized_queries',
    {
      title: 'See how much search Google anonymizes',
      description: 'How many clicks and impressions come from searches Google counts but does not name, in all and for the pages with the most. Use it to say how much a list of searches leaves out.',
      inputSchema: z.strictObject({ ...period, of: z.enum(['clicks', 'impressions']).optional().describe('What pages are listed by the most anonymized of (default clicks)') }),
      annotations: READS,
    },
    guarded(async ({ site_id, ...asked }: { site_id: string; of?: string } & SearchPeriod) => {
      const found = await api.anonymizedQueries(site_id, asked)
      return ok(formatAnonymized(found), { ...found })
    }),
  )
}
