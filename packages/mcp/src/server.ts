// The MCP server: each tool is one call (or, for wait_for_brief, a few) to the
// OpenOptimize public API. Scoring happens on the server, in packages/scorer;
// this package only shapes the draft and the answers.

import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { z } from 'zod'
import { type Brief, type OpenOptimizeApi, type PostStatus, type Publication } from './api.ts'
import { digestBrief, formatAiScore, formatBrief, formatBriefList, formatConnections, formatProperties, formatScore, formatSend } from './format.ts'
import { registerAnalytics } from './analytics.ts'
import { registerBing } from './bing.ts'
import { registerLinks } from './links.ts'
import { markdownToBlocks } from './markdown.ts'
import { registerSiteLinks } from './siteLinks.ts'
import { fail, guarded, ok } from './results.ts'
import { registerReports } from './reports.ts'
import { registerChanges } from './changes.ts'
import { registerCrawlers } from './crawlers.ts'
import { registerIndexing } from './indexing.ts'
import { registerAlerts } from './alerts.ts'
import { registerAllSites } from './allSites.ts'
import { registerSharing } from './sharing.ts'
import { registerSearchConsole } from './searchConsole.ts'

export const SERVER_NAME = 'openoptimize'
export const SERVER_VERSION = '0.1.0'

export type ServerOptions = {
  /** How long wait_for_brief waits between checks. */
  pollMs?: number
  /** Swappable so tests need not wait in real time. */
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>
}

const STATES = ['building', 'choosing', 'ready', 'failed', 'done'] as const
// A brief stops changing on its own once it reaches one of these.
const SETTLED: ReadonlySet<Brief['status']> = new Set(['ready', 'failed', 'choosing'])

const sleepFor = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason)
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    const onAbort = () => {
      clearTimeout(timer)
      reject(signal?.reason)
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })

export function createServer(api: OpenOptimizeApi, options: ServerOptions = {}): McpServer {
  const pollMs = options.pollMs ?? 5000
  const sleep = options.sleep ?? sleepFor

  const server = new McpServer(
    { name: SERVER_NAME, version: SERVER_VERSION },
    {
      instructions:
        'OpenOptimize builds a content brief from the pages ranking for a keyword, then scores a draft against it out of 100. ' +
        'Typical flow: create_brief, then wait_for_brief, then get_brief for the terms and word count, write the draft, and score_draft it. ' +
        'save_draft stores a draft with its slug, excerpt, featured image and social sharing fields, and get_draft reads it back. ' +
        'Once a draft is saved, get_links lists the pages of the same site it could link to, add_link links one and skip_link sets one aside. ' +
        'send_to_wordpress sends the saved draft to a site from list_wordpress_connections. ' +
        'Improve the draft with the listed next steps and score it again. Building a brief costs search and fetch credits, so reuse an existing brief (list_briefs) when one fits. ' +
        'It also stores Google Search Console figures for each site: list_sites, then query_search_console for any question about clicks, impressions, CTR or position, or find_declining_pages and find_search_opportunities for where to start. ' +
        'For a site’s internal links, get_internal_links_report says what to fix and get_page_links covers one page. ' +
        'get_indexing says which of a site’s pages Google has in its index and get_core_web_vitals how fast people find them. ' +
        'When a site’s server log is sent here, get_crawlers says which search engines and AI tools read it, list_crawled_pages which pages they were given, refused or never asked for, and get_page_crawlers the same for one page. ' +
        'Asked what changed or what needs a look, start with list_alerts, then get_alert for the pages and searches behind one. ' +
        'For several sites at once use compare_sites, sites_needing_attention and changes_across_sites, and check_site_move for a site that moved to a new address. ' +
        'list_site_reports and read_site_report give the reports people here have built, and list_shared_links says what of a site is shared with a link.',
    },
  )

  server.registerTool(
    'list_briefs',
    {
      title: 'List briefs',
      description: 'List the briefs in the workspace, newest first. Filter by text in the keyword or by state.',
      inputSchema: {
        q: z.string().optional().describe('Text to find in the keyword or title'),
        state: z.enum(STATES).optional().describe('Only briefs in this state'),
        page: z.number().int().min(1).optional().describe('Page number, from 1'),
        page_size: z.number().int().min(1).max(200).optional().describe('Briefs per page, up to 200 (default 50)'),
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async (args: { q?: string; state?: string; page?: number; page_size?: number }) => {
      const list = await api.listBriefs(args)
      return ok(formatBriefList(list), { ...list })
    }),
  )

  server.registerTool(
    'get_brief',
    {
      title: 'Get a brief',
      description:
        'Get one brief: its status, the terms to use with how many times to use each, the questions people ask, the word count to aim for, and the facts AI answers repeat with which ones the writer marked as covered or set aside. While it is choosing, it lists the pages found.',
      inputSchema: { id: z.string().min(1).describe('The brief ID') },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async ({ id }: { id: string }) => {
      const digest = digestBrief(await api.getBrief(id))
      return ok(formatBrief(digest), { ...digest })
    }),
  )

  server.registerTool(
    'create_brief',
    {
      title: 'Create a brief',
      description:
        'Start building a brief for a keyword. This searches and fetches the ranking pages, which costs credits, and takes a minute or two. ' +
        'Call wait_for_brief afterward. With choose_pages, it stops after the search so you can pick the pages with choose_pages.',
      inputSchema: {
        keyword: z.string().min(1).describe('The keyword to rank for'),
        country: z.string().optional().describe('Two-letter market code, for example AU (the default), US or GB'),
        language: z.string().optional().describe('Language code, for example en (the default)'),
        device: z.enum(['desktop', 'mobile']).optional().describe('Search results to read (default desktop)'),
        also: z.array(z.string()).optional().describe('Other keywords the page should also cover'),
        choose_pages: z.boolean().optional().describe('Stop after the search so the pages can be chosen first'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    },
    guarded(async (args: { keyword: string; country?: string; language?: string; device?: string; also?: string[]; choose_pages?: boolean }) => {
      const digest = digestBrief(await api.createBrief(args))
      return ok(`${formatBrief(digest)}\n\nCall wait_for_brief with id ${digest.id} to wait until it is built.`, { ...digest })
    }),
  )

  server.registerTool(
    'choose_pages',
    {
      title: 'Choose pages',
      description:
        'Pick the pages a brief is built from, by URL. Use it on a brief that is choosing, or to rebuild a ready brief from other pages. Then call wait_for_brief.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        urls: z.array(z.string().url()).describe('The page URLs to build from, out of those the brief lists. Can be empty when `added` has enough'),
        added: z.array(z.string().url()).optional().describe('Public addresses of your own to read as well, for pages the brief does not list'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    guarded(async ({ id, urls, added }: { id: string; urls: string[]; added?: string[] }) => {
      const digest = digestBrief(await api.choosePages(id, urls, added))
      return ok(`${formatBrief(digest)}\n\nCall wait_for_brief with id ${digest.id} to wait until it is built.`, { ...digest })
    }),
  )

  server.registerTool(
    'cover_related_searches',
    {
      title: 'Cover related searches',
      description:
        'While a brief is choosing its pages, also cover some of the related searches it lists. Each one is one more paid search. The brief then goes back to choosing with their results added. Call wait_for_brief afterward, then choose_pages.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        also: z.array(z.string()).min(1).describe('Searches to cover, exactly as the brief lists them under related'),
        urls: z.array(z.string().url()).optional().describe('The pages picked so far, to keep them picked'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    },
    guarded(async ({ id, also, urls }: { id: string; also: string[]; urls?: string[] }) => {
      const digest = digestBrief(await api.coverRelated(id, also, urls))
      return ok(`${formatBrief(digest)}\n\nCall wait_for_brief with id ${digest.id} to wait for the search.`, { ...digest })
    }),
  )

  server.registerTool(
    'wait_for_brief',
    {
      title: 'Wait for a brief',
      description: `Check a brief every ${Math.round(pollMs / 1000)} seconds until it is ready, has failed or is waiting for pages to be chosen, or until the time runs out.`,
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        timeout_seconds: z.number().int().min(1).max(3600).optional().describe('How long to wait at most (default 300)'),
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async ({ id, timeout_seconds }: { id: string; timeout_seconds?: number }, signal, progress) => {
      const limitMs = (timeout_seconds ?? 300) * 1000
      let waited = 0
      let brief = await api.getBrief(id)
      while (!SETTLED.has(brief.status) && waited < limitMs) {
        await progress(waited, limitMs, `${brief.status}${brief.progress ? `: ${brief.progress}` : ''}`)
        const step = Math.min(pollMs, limitMs - waited)
        await sleep(step, signal)
        waited += step
        brief = await api.getBrief(id)
      }
      const digest = digestBrief(brief)
      const settled = SETTLED.has(brief.status)
      const lead = settled ? '' : `Still ${brief.status} after ${Math.round(waited / 1000)} seconds. Call wait_for_brief again to keep waiting.\n\n`
      return ok(lead + formatBrief(digest), { ...digest, settled, waited_seconds: Math.round(waited / 1000) })
    }),
  )

  server.registerTool(
    'score_draft',
    {
      title: 'Score a draft',
      description:
        'Score a draft against a ready brief, out of 100, and get the terms to add or cut and the next steps. Send the draft as Markdown or as Tiptap JSON, not both. Nothing is saved.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        markdown: z.string().optional().describe('The draft as Markdown: # headings, lists, quotes, images and paragraphs'),
        doc: z.record(z.string(), z.unknown()).optional().describe('The draft as a Tiptap (ProseMirror) JSON document'),
        seo_title: z.string().optional().describe('The SEO title, scored for the keyword and its length'),
        description: z.string().optional().describe('The meta description, scored for the keyword and its length'),
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async (args: { id: string; markdown?: string; doc?: Record<string, unknown>; seo_title?: string; description?: string }) => {
      const hasMarkdown = args.markdown !== undefined
      const hasDoc = args.doc !== undefined
      if (hasMarkdown === hasDoc) return fail('Send the draft as either markdown or doc, not both and not neither.')
      const body = {
        ...(hasDoc ? { doc: args.doc } : { blocks: markdownToBlocks(args.markdown ?? '') }),
        seo_title: args.seo_title ?? '',
        description: args.description ?? '',
      }
      const result = await api.score(args.id, body)
      return ok(formatScore(result), { ...result })
    }),
  )

  server.registerTool(
    'get_ai_score',
    {
      title: 'Get the AI search score',
      description:
        "Read a saved draft's AI search score out of 100: which facts AI answers share it covers, whether it answers up front, and how easy it is to read and quote, with what to fix. Separate from the content score. It reads the last check made in the app and never starts one, so it costs nothing.",
      inputSchema: { id: z.string().min(1).describe('The brief ID') },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async ({ id }: { id: string }) => {
      const result = await api.aiScore(id)
      return ok(formatAiScore(result), { ...result })
    }),
  )

  server.registerTool(
    'get_draft',
    {
      title: 'Get a draft',
      description:
        'Read a brief\'s saved draft: the text as Tiptap JSON, the SEO title, meta description, slug, excerpt and featured image (with which image "first" comes to), the social title, description and image a shared link shows, the revision and the score. Only the text, SEO title and meta description are scored.',
      inputSchema: { id: z.string().min(1).describe('The brief ID') },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async ({ id }: { id: string }) => {
      const draft = await api.getDraft(id)
      const lines = [
        `Draft of brief ${id}, revision ${draft.revision}. Score ${draft.score ?? 'not scored'}, ${draft.words} words.`,
        `SEO title: ${draft.seo_title || '(none)'}`,
        `Meta description: ${draft.description || '(none)'}`,
        formatProperties(draft.slug, draft.properties),
      ]
      return ok(lines.join('\n'), { ...draft })
    }),
  )

  server.registerTool(
    'save_draft',
    {
      title: 'Save a draft',
      description:
        'Save a brief\'s draft and its page fields, and score it. Anything you leave out is kept as it is: send only the slug to change only the slug. ' +
        'Send the text as Tiptap JSON in doc; without doc the saved text is kept. The slug is lower case letters, digits and hyphens, at most 200 characters; an empty string clears it. ' +
        'The featured image is first (the first image in the draft), none, or chosen with featured_image set to an upload id of this brief. ' +
        'The social fields are what a shared link shows; leave them empty to use the SEO title, meta description and featured image. ' +
        'Pass the revision from get_draft to refuse the save if someone changed the draft since.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        doc: z.record(z.string(), z.unknown()).optional().describe('The draft as a Tiptap (ProseMirror) JSON document. Left out, the saved text is kept'),
        revision: z.number().int().min(0).optional().describe('The revision you read. Left out, the current one is used'),
        seo_title: z.string().optional().describe('The SEO title, scored for the keyword and its length'),
        description: z.string().optional().describe('The meta description, scored for the keyword and its length'),
        slug: z.string().optional().describe('The page address, for example best-gutter-guards. Not scored'),
        excerpt: z.string().optional().describe('A short summary for listing pages, up to 1,000 characters. Not scored'),
        featured_mode: z.enum(['first', 'none', 'chosen']).optional().describe('Which image is the featured one'),
        featured_image: z.string().optional().describe('An upload id of this brief. Only with featured_mode chosen'),
        featured_alt: z.string().optional().describe('Alt text for the featured image, up to 300 characters. Not scored'),
        social_title: z.string().optional().describe('The title a shared link shows, up to 300 characters. Empty uses the SEO title. Not scored'),
        social_description: z.string().optional().describe('The description a shared link shows, up to 1,000 characters. Empty uses the meta description. Not scored'),
        social_image_mode: z.enum(['featured', 'chosen']).optional().describe('Whether a shared link shows the featured image or one of its own'),
        social_image: z.string().optional().describe('An upload id of this brief. Only with social_image_mode chosen'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: false },
    },
    guarded(
      async (args: {
        id: string
        doc?: Record<string, unknown>
        revision?: number
        seo_title?: string
        description?: string
        slug?: string
        excerpt?: string
        featured_mode?: 'first' | 'none' | 'chosen'
        featured_image?: string
        featured_alt?: string
        social_title?: string
        social_description?: string
        social_image_mode?: 'featured' | 'chosen'
        social_image?: string
      }) => {
        // Without the text or a revision, the saved draft supplies them, so a properties-only save keeps the words.
        const current = args.doc === undefined || args.revision === undefined ? await api.getDraft(args.id) : null
        const featured = {
          ...(args.featured_mode !== undefined ? { mode: args.featured_mode } : {}),
          ...(args.featured_image !== undefined ? { image: args.featured_image } : {}),
          ...(args.featured_alt !== undefined ? { alt: args.featured_alt } : {}),
        }
        const socialImage = {
          ...(args.social_image_mode !== undefined ? { mode: args.social_image_mode } : {}),
          ...(args.social_image !== undefined ? { image: args.social_image } : {}),
        }
        const social = {
          ...(args.social_title !== undefined ? { title: args.social_title } : {}),
          ...(args.social_description !== undefined ? { description: args.social_description } : {}),
          ...(Object.keys(socialImage).length ? { image: socialImage } : {}),
        }
        const properties = {
          ...(args.excerpt !== undefined ? { excerpt: args.excerpt } : {}),
          ...(Object.keys(featured).length ? { featured } : {}),
          ...(Object.keys(social).length ? { social } : {}),
        }
        const saved = await api.saveDraft(args.id, {
          doc: args.doc ?? current!.doc,
          revision: args.revision ?? current!.revision,
          ...(args.seo_title !== undefined ? { seo_title: args.seo_title } : {}),
          ...(args.description !== undefined ? { description: args.description } : {}),
          ...(args.slug !== undefined ? { slug: args.slug } : {}),
          ...(Object.keys(properties).length ? { properties } : {}),
        })
        const text = [`Saved revision ${saved.revision}. Score ${saved.score ?? 'not scored'}, ${saved.words} words.`, formatProperties(saved.slug, saved.properties)]
        return ok(text.join('\n'), { ...saved })
      },
    ),
  )

  server.registerTool(
    'set_done',
    {
      title: 'Mark a draft done',
      description:
        'Mark a brief\'s draft as done when the writing is finished, or undo it with done set to false. It shows in the app and in list_briefs with state done, and sends a draft.done webhook. It never changes the score. The token\'s owner must be able to edit the draft.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        done: z.boolean().describe('True to mark the draft done, false to undo it'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    },
    guarded(async ({ id, done }: { id: string; done: boolean }) => {
      const summary = await api.setDone(id, done)
      const state = summary.done ? `Marked done by ${summary.done.by}.` : 'Not marked done.'
      return ok(`Brief ${summary.id}: "${summary.keyword}". ${state}`, { id: summary.id, done: summary.done ?? null })
    }),
  )

  server.registerTool(
    'list_wordpress_connections',
    {
      title: 'List the connected WordPress sites',
      description:
        'List the WordPress sites a draft can be sent to: the id, name, address and time zone, whether it can be used now, and whether you may publish live there or only send drafts.',
      inputSchema: {},
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    guarded(async () => {
      const connections = await api.listConnections()
      return ok(formatConnections(connections), { connections })
    }),
  )

  server.registerTool(
    'send_to_wordpress',
    {
      title: 'Send a draft to WordPress',
      description:
        'Send a brief\'s saved draft to WordPress and wait until it is there. The first send makes a post and later ones update it. ' +
        'It is filed as it was last time, or as a draft, unless you give a status. ' +
        'Publishing, scheduling, or changing a post that is already live needs live set to true, and only works where the connection allows it: ask the person first. ' +
        'If someone changed the post in WordPress, or a first send finds a post there that this draft may be meant for, or the site cannot be checked for one, nothing is written and you get the choices. Ask the person, and never overwrite unasked.',
      inputSchema: {
        id: z.string().min(1).describe('The brief ID'),
        connection_id: z.string().min(1).describe('The site, from list_wordpress_connections'),
        status: z.enum(['draft', 'pending', 'future', 'publish', 'private']).optional().describe('What the post becomes. pending is for review, and future is scheduled for date'),
        date: z.string().optional().describe('When a scheduled post goes live, by the site\'s own clock, for example 2027-01-05T09:00. Only used with status future'),
        post_type: z.string().optional().describe('One of the connection\'s types, for example post or page. It can\'t change once sent'),
        live: z.boolean().optional().describe('True to go ahead with anything that is or becomes live. Only when the person asked for it'),
        revision: z.number().int().min(0).optional().describe('The draft revision the person agreed to, from get_draft or save_draft. Always give it with live: it refuses to send if someone changed the draft since'),
        overwrite: z.string().optional().describe('After a conflict: the value it gave, to write over what is in WordPress'),
        as_new: z.boolean().optional().describe('After a conflict: true to make a new post and leave the old one. On a first send: true to make a new draft whatever is there'),
        timeout_seconds: z.number().int().min(1).max(3600).optional().describe('How long to wait at most (default 300)'),
      },
      annotations: { readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: true },
    },
    guarded(
      async (
        args: {
          id: string
          connection_id: string
          status?: PostStatus
          date?: string
          post_type?: string
          live?: boolean
          revision?: number
          overwrite?: string
          as_new?: boolean
          timeout_seconds?: number
        },
        signal,
        progress,
      ) => {
        const settings = {
          ...(args.status !== undefined ? { status: args.status } : {}),
          ...(args.date !== undefined ? { date: args.date } : {}),
          ...(args.post_type !== undefined ? { post_type: args.post_type } : {}),
        }
        // With the send, so a refused one leaves how it is filed alone.
        const started = await api.send(args.id, args.connection_id, {
          ...(Object.keys(settings).length ? { settings } : {}),
          ...(args.revision !== undefined ? { revision: args.revision } : {}),
          ...(args.live !== undefined ? { live: args.live } : {}),
          ...(args.overwrite !== undefined ? { overwrite: args.overwrite } : {}),
          ...(args.as_new !== undefined ? { as_new: args.as_new } : {}),
        })
        const limitMs = (args.timeout_seconds ?? 300) * 1000
        let waited = 0
        for (;;) {
          let publication: Publication
          try {
            publication = await api.getPublication(started.publication_id)
          } catch (e) {
            if (signal?.aborted) throw e
            throw new Error(`The send had started, but its result could not be read (${e instanceof Error ? e.message : 'no answer'}). It continues without you: do not send it again now. Look at publication ${started.publication_id} later.`)
          }
          const attempt = publication.attempts.find((a) => a.id === started.id) ?? started
          if (attempt.status !== 'sending' || waited >= limitMs) {
            const { attempts: _, ...rest } = publication
            const structured = { publication: rest, attempt }
            if (attempt.status === 'sending') {
              return ok(`Still sending after ${Math.round(waited / 1000)} seconds. It continues without you: do not send it again now.`, structured)
            }
            const said = formatSend(publication, attempt)
            return attempt.status === 'sent' ? ok(said, structured) : { ...fail(said), structuredContent: structured }
          }
          await progress(waited, limitMs, publication.progress || 'Sending')
          const step = Math.min(pollMs, limitMs - waited)
          await sleep(step, signal)
          waited += step
        }
      },
    ),
  )

  registerLinks(server, api)
  registerSearchConsole(server, api)
  registerAnalytics(server, api)
  registerReports(server, api)
  registerChanges(server, api)
  registerCrawlers(server, api)
  registerSiteLinks(server, api)
  registerIndexing(server, api)
  registerBing(server, api)
  registerAlerts(server, api)
  registerAllSites(server, api)
  registerSharing(server, api)

  return server
}
