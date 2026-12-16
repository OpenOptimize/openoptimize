#!/usr/bin/env node
// Entry point: reads the address and token from the environment and serves
// the tools over stdio. Stdout belongs to the protocol, so messages go to stderr.

import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js'
import { OpenOptimizeApi, readConfig } from './api.ts'
import { createServer } from './server.ts'

const config = readConfig(process.env)
if ('problems' in config) {
  for (const problem of config.problems) process.stderr.write(`openoptimize-mcp: ${problem}\n`)
  process.exit(1)
}

const server = createServer(new OpenOptimizeApi(config))
await server.connect(new StdioServerTransport())
process.stderr.write(`openoptimize-mcp: serving ${config.baseUrl}\n`)
