#!/usr/bin/env node
// Server entry point: JSON on stdin, JSON on stdout, run by the backend as it runs the
// scorer (decision 0004). The shapes are in the README.
import { handle } from './request.ts'

const chunks: Buffer[] = []
process.stdin.on('data', (c: Buffer) => chunks.push(c))
process.stdin.on('end', () => {
  try {
    process.stdout.write(JSON.stringify(handle(JSON.parse(Buffer.concat(chunks).toString('utf8')))))
  } catch (e) {
    process.stderr.write(String(e instanceof Error ? e.message : e))
    process.exitCode = 1
  }
})
