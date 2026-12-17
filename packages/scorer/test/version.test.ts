import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { SCORER_VERSION } from '../src/index.ts'

const pkg = JSON.parse(readFileSync(fileURLToPath(new URL('../package.json', import.meta.url)), 'utf8')) as { version: string }

describe('package metadata', () => {
  it('keeps package.json version aligned with SCORER_VERSION', () => {
    expect(pkg.version).toBe(SCORER_VERSION)
  })
})