// How every tool answers: text with the same facts as an object, and errors the agent can read.

import type { RequestHandlerExtra } from '@modelcontextprotocol/sdk/shared/protocol.js'
import type { CallToolResult, ServerNotification, ServerRequest } from '@modelcontextprotocol/sdk/types.js'
import { ApiError } from './api.ts'

export const ok = (text: string, structured: Record<string, unknown>): CallToolResult => ({
  content: [{ type: 'text', text }],
  structuredContent: structured,
})

export const fail = (text: string): CallToolResult => ({ content: [{ type: 'text', text }], isError: true })

/** Every tool reports API and network errors the same way, as a tool error the agent can read. */
export const guarded =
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

export type Progress = (progress: number, total: number, message: string) => Promise<void>

// Progress notifications let a client that asked for them keep a long wait alive.
const progressFor = (extra: Extra): Progress => {
  const token = extra._meta?.progressToken
  if (token === undefined) return async () => {}
  return (progress, total, message) =>
    extra.sendNotification({ method: 'notifications/progress', params: { progressToken: token, progress, total, message } })
}
