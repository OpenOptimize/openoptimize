// The server's WordPress renderer (packages/render) knows the draft only as JSON. This holds it to
// the editor's own schema and to the exports' own link rule, so neither can move without it.
import { getSchema } from '@tiptap/core'
import { expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { safeLink } from '../src/lib/export'
import { MARKS, NODES, safeLink as renderSafeLink } from '../../packages/render/src/index'

it('has a rule for every node and mark a draft can hold', () => {
  const schema = getSchema(draftExtensions())
  expect([...NODES].sort()).toEqual(Object.keys(schema.nodes).sort())
  expect([...MARKS].sort()).toEqual(Object.keys(schema.marks).sort())
})

it('drops the links the exports drop', () => {
  const schemes = ['https:', 'HTTP:', 'mailto:', 'tel:', 'javascript:', 'JaVa\tScript:', ' javascript:', '\u0001vbscript:', 'data:', 'ftp:', 'x+y.z-1:', '1a:', '', '/', '//', '#', '?a=b:']
  for (const scheme of schemes) expect([scheme, renderSafeLink(`${scheme}x`)]).toEqual([scheme, safeLink(`${scheme}x`)])
})
