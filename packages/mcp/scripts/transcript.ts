// Runs the server the way an agent would, over stdio, and prints what each
// step sent and got back. It needs a running OpenOptimize with at least one
// ready brief, and it never creates a brief, so it costs nothing.
//
//   OPENOPTIMIZE_URL=http://localhost:8000 OPENOPTIMIZE_TOKEN=oo_... node scripts/transcript.ts

import { fileURLToPath } from 'node:url'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport, getDefaultEnvironment } from '@modelcontextprotocol/sdk/client/stdio.js'
import type { CallToolResult } from '@modelcontextprotocol/sdk/types.js'

const url = process.env.OPENOPTIMIZE_URL
const token = process.env.OPENOPTIMIZE_TOKEN
if (!url || !token) {
  process.stderr.write('Set OPENOPTIMIZE_URL and OPENOPTIMIZE_TOKEN first.\n')
  process.exit(1)
}

const DRAFT = `# Draft for the transcript

A short draft to show what score_draft sends back.

## Why it matters

- It shows the score
- It shows the terms to add

![A picture](picture.jpg)
`

const entry = fileURLToPath(new URL('../src/index.ts', import.meta.url))
const transport = new StdioClientTransport({
  command: process.execPath,
  args: [entry],
  // Only what the server needs, so nothing else from this shell reaches it.
  env: { ...getDefaultEnvironment(), OPENOPTIMIZE_URL: url, OPENOPTIMIZE_TOKEN: token },
  stderr: 'inherit',
})
const client = new Client({ name: 'openoptimize-transcript', version: '0.0.0' })

const rule = (title: string) => console.log(`\n=== ${title} ${'='.repeat(Math.max(0, 70 - title.length))}`)
const text = (r: CallToolResult) => r.content.map((c) => (c.type === 'text' ? c.text : `[${c.type}]`)).join('\n')

async function step(name: string, args: Record<string, unknown>): Promise<CallToolResult> {
  rule(`call ${name}`)
  console.log(`> ${JSON.stringify(args)}`)
  const result = (await client.callTool({ name, arguments: args })) as CallToolResult
  console.log(result.isError ? `(tool error)\n${text(result)}` : text(result))
  return result
}

try {
  rule('initialise')
  await client.connect(transport)
  const info = client.getServerVersion()
  console.log(`Connected to ${info?.name} ${info?.version}`)
  console.log(client.getInstructions() ?? '')

  rule('list tools')
  const { tools } = await client.listTools()
  for (const t of tools) console.log(`- ${t.name}: ${t.description ?? ''}`)

  const list = await step('list_briefs', { state: 'ready', page_size: 5 })
  const items = (list.structuredContent?.items ?? []) as { id: string }[]
  const first = items[0]
  if (list.isError) {
    console.log('\nStopped: list_briefs failed.')
    process.exitCode = 1
  } else if (!first) {
    console.log('\nNo ready brief to go on with. Build one in the app, then run this again.')
  } else {
    await step('get_brief', { id: first.id })
    await step('score_draft', {
      id: first.id,
      markdown: DRAFT,
      seo_title: 'Draft for the transcript',
      description: 'A short draft to show what score_draft sends back.',
    })
  }
} finally {
  await client.close()
}
