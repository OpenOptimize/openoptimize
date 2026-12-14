// @vitest-environment jsdom
import { generateJSON, type JSONContent } from '@tiptap/react'
import { describe, expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { cleanPaste } from '../src/lib/paste'
import docs from './fixtures/paste/google-docs.html?raw'
import web from './fixtures/paste/web-page.html?raw'
import word from './fixtures/paste/word.html?raw'

type Sketch = string | [string, ...Sketch[]]
const text = (n: JSONContent): string => (n.text ?? '') + (n.content ?? []).map(text).join('')

/** The shape of a document, small enough to read in a test. */
function sketch(n: JSONContent): Sketch {
  if (n.type === 'heading') return `h${n.attrs?.level}:${text(n)}`
  if (n.type === 'paragraph') return `p:${text(n)}`
  if (n.type === 'image') return `img:${n.attrs?.src}`
  return [n.type ?? '', ...(n.content ?? []).map(sketch)]
}

function marks(n: JSONContent, out: Record<string, string[]> = {}): Record<string, string[]> {
  if (n.type === 'text' && n.marks?.length) out[n.text ?? ''] = n.marks.map((m) => (m.type === 'link' ? `link:${m.attrs?.href}` : m.type)).sort()
  for (const child of n.content ?? []) marks(child, out)
  return out
}

const read = (html: string) => generateJSON(cleanPaste(html), draftExtensions()) as JSONContent
const item = (...content: Sketch[]): Sketch => ['listItem', ...content]
const row = (cell: string, ...cells: string[]): Sketch => ['tableRow', ...cells.map((c): Sketch => [cell, `p:${c}`])]

// Each sample uses a different deep heading; each keeps its own level.
const body = (deep: number): Sketch[] => [
  'h1:Gutter cleaning cost guide',
  'p:Most homes pay between $150 and $250, depending on height. See the price list.',
  `h${deep}:Deep heading`,
  ['bulletList', item('p:Single storey', ['bulletList', item('p:With guards')]), item('p:Double storey')],
  ['orderedList', item('p:Book'), item('p:Pay')],
]
const MARKS = { 'between $150 and $250': ['bold'], ', depending on height': ['italic'], 'price list': ['link:https://example.com/prices'] }
const table = (head: string): Sketch => ['table', row(head, 'Job', 'Cost'), row('tableCell', 'Clean', '$150')]

describe('pasting', () => {
  it('keeps the structure of a Google Docs selection and drops its styling', () => {
    const doc = read(docs)
    expect(sketch(doc)).toEqual(['doc', ...body(4), table('tableCell'), 'img:https://lh7-rt.googleusercontent.com/docsz/AD_4nXexample'])
    expect(marks(doc)).toEqual(MARKS)
  })

  it('rebuilds lists from a Word selection and leaves out a picture on the writer’s disk', () => {
    const doc = read(word)
    expect(sketch(doc)).toEqual(['doc', ...body(5), table('tableCell')])
    expect(marks(doc)).toEqual(MARKS)
  })

  it('keeps the structure of a web page selection', () => {
    const doc = read(web)
    expect(sketch(doc)).toEqual(['doc', ...body(6), table('tableHeader'), 'img:https://example.com/images/gutters.jpg'])
    expect(marks(doc)).toEqual(MARKS)
    expect(JSON.stringify(doc)).not.toContain('track')
  })

  it('carries nothing but the address on a pasted link and the address and description on a picture', () => {
    const json = JSON.stringify(read(web))
    expect(json).not.toMatch(/nofollow|_blank|wp-image|rgb\(/)
    expect(json).toContain('A worker clearing a gutter')
  })
})
