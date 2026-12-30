// The internal link tools: which of the site's pages a draft could link to, and acting on one of them.
// The server finds the places, the same every time. Weighing them up by meaning is the agent's part.

import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import type { DraftLinks, LinkPage, OpenOptimizeApi } from './api.ts'
import { guarded, ok } from './results.ts'

const STATES = ['good', 'check', 'no_words', 'linked', 'skipped'] as const

const HEADINGS: Record<LinkPage['state'], string> = {
  good: "Good matches: the draft has the page's own words",
  check: 'Check the fit: the draft only has a term the brief and the page share, so read the sentence first',
  no_words: 'No words yet: nothing in the draft fits',
  linked: 'Linked already',
  skipped: 'Skipped',
}

const WHY_NONE: Record<Exclude<DraftLinks['state'], 'ready'>, string> = {
  no_site: 'This brief has no site, so there are no pages to link to. Someone can choose one in the app.',
  no_brief: 'This brief is not built yet, so its pages to link to are not known.',
  unread: "None of the site's pages have been read yet. An owner or admin can read them in the app.",
}

const SOURCES: Record<string, string> = {
  keyword: 'its target keyword',
  title: 'its title',
  h1: 'its main heading',
  h2: 'one of its headings',
  slug: 'its address',
  search: 'a Search Console search',
  term: 'words it uses often',
  other: 'another phrase for it',
}

function formatPage(page: LinkPage, places: DraftLinks['places']): string[] {
  const lines = [`- ${page.title || page.address}: ${page.address}`]
  if (page.terms.length) lines.push(`  Shares: ${page.terms.slice(0, 5).join(', ')}${page.terms.length > 5 ? ` and ${page.terms.length - 5} more` : ''}`)
  if (page.competes) lines.push("  Its target keyword is this brief's own, so the two may compete.")
  if (page.state === 'no_words' && page.phrase) lines.push(`  Words to try: "${page.phrase}"`)
  if (page.state === 'good' || page.state === 'check') {
    const seen = page.impressions ? `, shown ${page.impressions} times` : ''
    lines.push(`  Matched "${page.phrase}" (${page.source ? (SOURCES[page.source] ?? page.source) : 'a term of the brief'}${seen})`)
  }
  for (const name of page.places.length ? page.places : page.place ? [page.place] : []) {
    const at = places[name]
    if (at) lines.push(`  ${name}${name === page.place && page.places.length > 1 ? ' (best)' : ''} "${at.words}" in: ${at.sentence}`)
  }
  return lines
}

export function formatLinks(links: DraftLinks): string {
  if (links.state !== 'ready') return WHY_NONE[links.state]
  const lines = [`${links.related} of the ${links.read} pages read on ${links.site ?? 'the site'} share a term with this brief. Draft revision ${links.revision}.`]
  for (const state of STATES) {
    const pages = links.pages.filter((p) => p.state === state)
    if (pages.length) lines.push('', `${HEADINGS[state]} (${pages.length})`, ...pages.flatMap((p) => formatPage(p, links.places)))
  }
  if (!links.pages.length) lines.push('None to show.')
  return lines.join('\n')
}

export function registerLinks(server: McpServer, api: OpenOptimizeApi): void {
  server.registerTool(
    'get_links',
    {
      title: 'List the pages a draft could link to',
      description:
        "List the pages of the brief's own site that its saved draft could link to, the most related first: why each is listed, the words that could carry the link, and the sentence around them. " +
        'Pages are matched on shared words, not on meaning, so weigh up whether each link helps the reader of that sentence before adding it. Nothing is changed.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        states: z.array(z.enum(STATES)).min(1).optional().describe('Only pages in these states. Left out, all of them'),
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async ({ id, states }: { id: string; states?: LinkPage['state'][] }) => {
      const all = await api.getLinks(id)
      const pages = states ? all.pages.filter((p) => states.includes(p.state)) : all.pages
      const used = new Set(pages.flatMap((p) => [p.place, ...p.places]))
      const links = { ...all, pages, places: Object.fromEntries(Object.entries(all.places).filter(([name]) => used.has(name))) }
      return ok(formatLinks(links), { ...links })
    }),
  )

  server.registerTool(
    'add_link',
    {
      title: 'Link to a page from a draft',
      description:
        "Put a link to one of the pages from get_links on words already in the saved draft, and save it. The words and the score stay as they are. " +
        'Places move when the draft changes, so call get_links again before giving a place for the next link. To take a link out, save the draft without it.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        address: z.string().min(1).describe('The page, as get_links gives it'),
        revision: z.number().int().min(0).describe('The draft revision from get_links, or from the last add_link when you leave out place'),
        place: z.string().optional().describe('Which place, for example 3:14-25, from get_links. Left out, the best one'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: false },
    },
    guarded(async ({ id, ...link }: { id: string; address: string; revision: number; place?: string }) => {
      const added = await api.addLink(id, link)
      return ok(`Linked "${added.place.words}" to ${added.address} in: ${added.place.sentence}\nSaved revision ${added.revision}.`, { ...added })
    }),
  )

  server.registerTool(
    'skip_link',
    {
      title: 'Skip a page, or bring it back',
      description: 'Stop suggesting a page for this draft, in the app and here, or bring it back with skipped set to false. It changes nothing in the draft or on the page.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        address: z.string().min(1).describe('The page, as get_links gives it'),
        skipped: z.boolean().optional().describe('False to bring it back. Left out, true'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    },
    guarded(async ({ id, address, skipped = true }: { id: string; address: string; skipped?: boolean }) => {
      const now = await api.skipLink(id, address, skipped)
      return ok(`${skipped ? 'Skipped' : 'Brought back'} ${address}. Skipped for this draft: ${now.skipped.length}.`, { ...now })
    }),
  )
}
