// The server's WordPress renderer (packages/render) knows the draft only as JSON. This holds it to
// the editor's own schema and to the exports' own link rule, so neither can move without it.
import { getSchema } from '@tiptap/core'
import { expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { safeLink } from '../src/lib/export'
import { handle, safeLink as renderSafeLink } from '../../packages/render/src/index'
import { CASES } from '../../packages/render/test/cases'
import { titled, UPLOAD } from '../../packages/render/test/nodes'

const schema = getSchema(draftExtensions())
const draft = JSON.stringify(titled(...Object.values(CASES)))
const rendered = (doc: string) => JSON.stringify(handle({ op: 'wordpress', doc: JSON.parse(doc), media: { [UPLOAD]: { id: 8, url: 'https://wp.example.test/a.png' } } }))

// With its name changed a node or mark is one the renderer doesn't know. If the answer is the same,
// there is no rule for it, or no case that has it. A paragraph is what unknown words become anyway.
const names = [...Object.keys(schema.nodes).filter((name) => name !== 'paragraph'), ...Object.keys(schema.marks)]
it.each(names)('has a rule and a case for %s', (name) => {
  expect(rendered(draft.replaceAll(`"type":"${name}"`, '"type":"unknown"'))).not.toBe(rendered(draft))
})

it('drops the links the exports drop', () => {
  const schemes = ['https:', 'HTTP:', 'mailto:', 'tel:', 'javascript:', 'JaVa\tScript:', ' javascript:', '\u0001vbscript:', 'data:', 'ftp:', 'x+y.z-1:', '1a:', '', '/', '//', '#', '?a=b:']
  for (const scheme of schemes) expect([scheme, renderSafeLink(`${scheme}x`)]).toEqual([scheme, safeLink(`${scheme}x`)])
})
