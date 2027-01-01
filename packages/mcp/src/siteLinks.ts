// A site's internal links: what to fix, and one page's links. The server counts and matches.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { LinksReport, OpenOptimizeApi, PageLinkers, PageLinks } from './api.ts'
import { guarded, ok } from './results.ts'

const SHOWS = ['none', 'few', 'broken', 'redirected', 'deep', 'words', 'most'] as const
const READS = { readOnlyHint: true, openWorldHint: false } as const
const site = z.string().min(1).describe('The site ID, from list_sites')
// Long lists are cut in the text; the object has them all.
const SHOWN = 30

export function formatReport(r: LinksReport): string {
  const lines = [`${r.total} rows. Links read on ${r.pages_read} of ${r.pages_listed} pages.`, ...r.notes.map((n) => `Note: ${n}`)]
  for (const row of r.rows) {
    // Unknown is left out, never written as 0.
    const values = r.columns.flatMap((c) => (row.values[c.key] === null || row.values[c.key] === undefined ? [] : [`${c.label}: ${row.values[c.key]}`]))
    lines.push(`- ${row.title || row.address}: ${row.address}`, `  ${values.join(', ')}. ${row.why}`)
  }
  if (r.page * 100 < r.total) lines.push(`More: ask again with page ${r.page + 1}.`)
  return lines.join('\n')
}

const said = (words: string[], inText: boolean) => `${words.map((w) => `"${w}"`).join(', ') || 'no words'}${inText ? '' : ' (menu or footer only)'}`
const more = (all: unknown[]) => (all.length > SHOWN ? [`  and ${all.length - SHOWN} more`] : [])

export function formatPage(links: PageLinks, linkers: PageLinkers): string {
  const counted = (n: number, read: number) => (read ? String(n) : 'not known until pages are read')
  const lines = [`Links read on ${links.read} of ${links.listed} pages.`, '', `Links to this page: ${counted(links.into.length, links.read)}`]
  lines.push(...links.into.slice(0, SHOWN).map((l) => `- ${l.address}: ${said(l.words, l.in_text)}`), ...more(links.into))
  if (links.out === null) lines.push('', 'Links on this page: not known until it is read.')
  else {
    lines.push('', `Links on this page: ${links.out.length}`)
    lines.push(
      ...links.out.slice(0, SHOWN).map((l) => `- ${l.address}: ${said(l.words, l.in_text)}${l.broken ? ` BROKEN, answers ${l.status}` : l.redirected ? ` redirects to ${l.final || 'another address'}` : ''}`),
      ...more(links.out),
    )
  }
  if (linkers.state === 'not_listed') lines.push('', 'Pages that should link here: it can’t be linked to as it stands (not read, or left out of search).')
  else if (linkers.state !== 'ready') lines.push('', 'Pages that should link here: it has no title or target keyword to look for.')
  else {
    lines.push('', `Pages that should link here: ${counted(linkers.matches.length, linkers.read)}`)
    lines.push(...linkers.matches.slice(0, SHOWN).map((m) => `- ${m.address}: link "${m.words}" in: ${m.sentence}`), ...more(linkers.matches))
  }
  return lines.join('\n')
}

export function registerSiteLinks(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'get_internal_links_report',
    {
      title: 'See what to fix in internal links',
      description: 'One view of a site’s internal links: none (pages nothing links to in its text), few, broken, redirected, deep (far from the home page), words (used to link) or most. Most impressions first where known.',
      inputSchema: z.strictObject({ site_id: site, show: z.enum(SHOWS).optional().describe('Default none'), page: z.number().int().min(1).optional().describe('100 rows a page') }),
      annotations: READS,
    },
    guarded(async ({ site_id, show, page }: { site_id: string; show?: string; page?: number }) => {
      const report = await api.linksReport(site_id, show, page)
      return ok(formatReport(report), { ...report })
    }),
  )

  server.registerTool(
    'get_page_links',
    {
      title: 'See one page’s internal links',
      description: 'For a page of a site, by its address: the pages that link to it, what it links to, and the pages that already write its name and should link to it, with the sentence.',
      inputSchema: z.strictObject({ site_id: site, address: z.string().min(1).describe('The page’s full address') }),
      annotations: READS,
    },
    guarded(async ({ site_id, address }: { site_id: string; address: string }) => {
      const [links, linkers] = await Promise.all([api.pageLinks(site_id, address), api.pageLinkers(site_id, address)])
      return ok(formatPage(links, linkers), { links, linkers })
    }),
  )
}
