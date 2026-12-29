// @vitest-environment jsdom
// The server reads a page's HTML as the editor does, to score it without opening it (decision 0112).
// These are what the editor makes of each page. The backend's tests hold the server to the same.
// After a change to what a draft can hold: UPDATE_DRAFT_HTML=1 npx vitest run test/draft-html.test.ts
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { generateJSON } from '@tiptap/react'
import { expect, it } from 'vitest'
import { blocksFromDoc } from '../../packages/scorer/src/tiptap'
import type { Block } from '../../packages/scorer/src/types'
import { draftExtensions } from '../src/lib/draft-schema'

const path = resolve(import.meta.dirname, '../../backend/tests/fixtures/draft-html.json')
const pages = JSON.parse(readFileSync(path, 'utf8')) as { html: string; blocks: Block[] }[]

it('makes the kept blocks of each page', () => {
  const made = pages.map(({ html }) => ({ html, blocks: blocksFromDoc(generateJSON(html, draftExtensions())) }))
  if (process.env.UPDATE_DRAFT_HTML) writeFileSync(path, `${JSON.stringify(made, null, 1)}\n`)
  else expect(made).toEqual(pages)
})
