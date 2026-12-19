// The MCP server: each tool is one call (or, for wait_for_brief, a few) to the
// OpenOptimize public API. Scoring happens on the server, in packages/scorer;
// this package only shapes the draft and the answers.

import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import type { RequestHandlerExtra } from '@modelcontextprotocol/sdk/shared/protocol.js'
import type { CallToolResult, ServerNotification, ServerRequest } from '@modelcontextprotocol/sdk/types.js'
import { z } from 'zod'
import { ApiError, type Brief, type OpenOptimizeApi } from './api.ts'
import { digestBrief, formatBrief, formatBriefList, formatScore } from './format.ts'
import { markdownToBlocks } from './markdown.ts'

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

const ok = (text: string, structured: Record<string, unknown>): CallToolResult => ({
  content: [{ type: 'text', text }],
  structuredContent: structured,
})

const fail = (text: string): CallToolResult => ({ content: [{ type: 'text', text }], isError: true })

/** Every tool reports API and network errors the same way, as a tool error the agent can read. */
const guarded =
  <A>(run: (args: A, signal: AbortSignal, progress: Progress) => Promise<CallToolResult>) =>
  async (args: A, extra: Extra): Promise<CallToolResult> => {
    try {
      return await run(args, extra.signal, progressFor(extra))
    } catch (err) {
      if (err instanceof ApiError) return fail(`OpenOptimize said: ${err.detail} (HTTP ${err.status})`)
      return fail(err instanceof Error ? err.message : String(err))
    }
  }

type Extra = RequestHandlerExtra<ServerRequest, ServerNotification>

type Progress = (progress: number, total: number, message: string) => Promise<void>

// Progress notifications let a client that asked for them keep a long wait alive.
const progressFor = (extra: Extra): Progress => {
  const token = extra._meta?.progressToken
  if (token === undefined) return async () => {}
  return (progress, total, message) =>
    extra.sendNotification({ method: 'notifications/progress', params: { progressToken: token, progress, total, message } })
}

export function createServer(api: OpenOptimizeApi, options: ServerOptions = {}): McpServer {
  const pollMs = options.pollMs ?? 5000
  const sleep = options.sleep ?? sleepFor

  const server = new McpServer(
    { name: SERVER_NAME, version: SERVER_VERSION },
    {
      instructions:
        'OpenOptimize builds a content brief from the pages ranking for a keyword, then scores a draft against it out of 100. ' +
        'Typical flow: create_brief, then wait_for_brief, then get_brief for the terms and word count, write the draft, and score_draft it. ' +
        'Improve the draft with the listed next steps and score it again. Building a brief costs search and fetch credits, so reuse an existing brief (list_briefs) when one fits.',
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
        'Get one brief: its status, the terms to use with how many times to use each, the questions people ask, the word count to aim for, and the facts AI answers repeat with which ones the writer ticked. While it is choosing, it lists the pages found.',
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
        'Call wait_for_brief afterwards. With choose_pages, it stops after the search so you can pick the pages with choose_pages.',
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
        urls: z.array(z.string().url()).min(1).describe('The page URLs to build from'),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    guarded(async ({ id, urls }: { id: string; urls: string[] }) => {
      const digest = digestBrief(await api.choosePages(id, urls))
      return ok(`${formatBrief(digest)}\n\nCall wait_for_brief with id ${digest.id} to wait until it is built.`, { ...digest })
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

  return server
}
