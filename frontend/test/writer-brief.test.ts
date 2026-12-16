// @vitest-environment jsdom
import { Editor, type JSONContent } from '@tiptap/react'
import { strFromU8, unzipSync } from 'fflate'
import { afterEach, describe, expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { toDocx } from '../src/lib/docx'
import { draftExports } from '../src/lib/export'
import { cleanPaste } from '../src/lib/paste'
import { findBriefTable, isBlank, isBriefLabel, moveBriefTable, startsWithBriefTable } from '../src/lib/writer-brief'

const t = (text: string) => ({ type: 'text', text })
const p = (text: string) => ({ type: 'paragraph', ...(text && { content: [t(text)] }) })
const cell = (type: string, text: string) => ({ type, content: [p(text)] })
const row = (type: string, ...cells: string[]) => ({ type: 'tableRow', content: cells.map((c) => cell(type, c)) })
const briefTable = { type: 'table', content: [row('tableHeader', 'Brief', ''), row('tableCell', 'Audience', 'Home bakers on a budget'), row('tableCell', 'Deadline', 'Friday')] }
const otherTable = { type: 'table', content: [row('tableHeader', 'Job', 'Cost'), row('tableCell', 'Clean', '$150')] }
const article = (...before: object[]): JSONContent => ({ type: 'doc', content: [...before, { type: 'heading', attrs: { level: 1 }, content: [t('Sourdough starter')] }, p('Feed the starter with flour.')] })

const editors: Editor[] = []
const make = (content: JSONContent) => {
  const editor = new Editor({ extensions: draftExtensions(), content })
  editors.push(editor)
  return editor
}
afterEach(() => { for (const e of editors.splice(0)) e.destroy() })

describe('isBriefLabel', () => {
  it('knows a cell that names a brief', () => {
    for (const label of ['Brief', 'brief:', ' BRIEF ', 'Writer’s brief', 'Content brief', 'Brief for the writer']) expect(isBriefLabel(label)).toBe(true)
  })
  it('leaves other words alone', () => {
    for (const label of ['', 'Briefly', 'Debrief notes', 'Job', 'In brief, gutters fill with leaves every autumn and need a clean at least twice a year']) expect(isBriefLabel(label)).toBe(false)
  })
})

describe('startsWithBriefTable', () => {
  const table = (first: string, caption = '') => `<table>${caption && `<caption>${caption}</caption>`}<tr><th>${first}</th><th></th></tr><tr><td>Audience</td><td>Bakers</td></tr></table>`
  it('spots a pasted table whose first cell says Brief', () => {
    expect(startsWithBriefTable(`${table('Brief')}<h1>Sourdough starter</h1>`)).toBe(true)
  })
  it('spots one named by its caption', () => {
    expect(startsWithBriefTable(table('Field', 'Writer’s brief'))).toBe(true)
  })
  it('looks through the wrappers word processors add and the blank lines before', () => {
    expect(startsWithBriefTable(`<meta charset="utf-8"><b id="docs-internal-guid-1" style="font-weight:normal"><p><br></p><div>${table('Brief')}</div></b>`)).toBe(true)
  })
  it('ignores a table that is not first, or that is about something else', () => {
    expect(startsWithBriefTable(`<p>Intro</p>${table('Brief')}`)).toBe(false)
    expect(startsWithBriefTable(table('Job'))).toBe(false)
    expect(startsWithBriefTable('<p>Brief</p>')).toBe(false)
    expect(startsWithBriefTable('')).toBe(false)
  })
})

describe('findBriefTable', () => {
  it('finds the brief table, not the article’s own tables', () => {
    const draft = make(article(otherTable, briefTable))
    expect(findBriefTable(draft.state.doc)?.node.textContent).toContain('Home bakers')
  })
  it('prefers the exact table that was pasted, whatever its first cell says', () => {
    const draft = make(article(otherTable))
    const pasted = draft.state.doc.firstChild!
    expect(findBriefTable(draft.state.doc, pasted)?.node.textContent).toContain('Clean')
  })
  it('finds a table named by the caption line above it', () => {
    const draft = make(article(p('Writer’s brief'), otherTable))
    expect(findBriefTable(draft.state.doc)).toMatchObject({ from: 0 })
  })
  it('finds nothing in a draft without one', () => {
    expect(findBriefTable(make(article(otherTable)).state.doc)).toBeNull()
  })
})

describe('moveBriefTable', () => {
  it('takes the table out of the draft and into an empty writer’s brief', () => {
    const draft = make(article(briefTable))
    const writer = make({ type: 'doc', content: [{ type: 'paragraph' }] })
    expect(moveBriefTable(draft, writer)).toBe(true)
    expect(draft.getText()).not.toContain('Home bakers')
    expect(draft.getJSON().content?.[0]?.type).toBe('heading')
    // A line after the table, so there is somewhere to keep typing.
    expect(writer.getJSON().content?.map((n) => n.type)).toEqual(['table', 'paragraph'])
  })
  it('adds it after what the writer’s brief already says', () => {
    const draft = make(article(briefTable))
    const writer = make({ type: 'doc', content: [p('Tone: friendly.')] })
    moveBriefTable(draft, writer)
    expect(writer.getJSON().content?.map((n) => n.type)).toEqual(['paragraph', 'table', 'paragraph'])
    expect(writer.getText()).toContain('Tone: friendly.')
  })
  it('takes a caption that arrived as a line above the table with it', () => {
    const draft = make(article(p('Writer’s brief'), otherTable))
    const writer = make({ type: 'doc', content: [{ type: 'paragraph' }] })
    moveBriefTable(draft, writer, draft.state.doc.child(1))
    expect(draft.getText()).not.toContain('Writer’s brief')
    expect(writer.getJSON().content?.map((n) => n.type)).toEqual(['paragraph', 'table', 'paragraph'])
    expect(writer.getText()).toContain('Writer’s brief')
  })
  it('leaves an ordinary line above the table where it is', () => {
    const draft = make(article(p('Costs below.'), briefTable))
    const writer = make({ type: 'doc', content: [{ type: 'paragraph' }] })
    moveBriefTable(draft, writer)
    expect(draft.getText()).toContain('Costs below.')
  })
  it('does nothing when there is no brief table', () => {
    const draft = make(article(otherTable))
    const writer = make({ type: 'doc', content: [{ type: 'paragraph' }] })
    expect(moveBriefTable(draft, writer)).toBe(false)
    expect(draft.getText()).toContain('Clean')
    expect(isBlank(writer.getJSON())).toBe(true)
  })
})

describe('exports never carry the writer’s brief', () => {
  it('leaves it out of copy, HTML, Markdown and Word', async () => {
    // A pasted brief table, moved out of the draft with one click.
    const draft = make(article(briefTable))
    const writer = make({ type: 'doc', content: [p('Angle: cheap and quick.')] })
    moveBriefTable(draft, writer)

    const out = draftExports(draft, 'https://oo.example')
    const word = await toDocx(out.json, { title: 'sourdough starter' })
    const wordXml = strFromU8(unzipSync(new Uint8Array(await word.arrayBuffer()))['word/document.xml']!)
    for (const text of [out.html, out.text, out.markdown, wordXml]) {
      expect(text).toContain('Feed the starter with flour.')
      for (const instruction of ['Home bakers', 'Deadline', 'Angle: cheap']) expect(text).not.toContain(instruction)
    }
    expect(writer.getText()).toContain('Home bakers')
  })

  it('reads a pasted brief table through the same schema as the draft', () => {
    const html = cleanPaste('<table><tr><th>Brief</th><th></th></tr><tr><td>Tone</td><td>Plain</td></tr></table>')
    const writer = make({ type: 'doc', content: [{ type: 'paragraph' }] })
    writer.commands.setContent(html)
    expect(writer.getJSON().content?.[0]?.type).toBe('table')
  })
})

describe('isBlank', () => {
  it('treats an empty paragraph as nothing written', () => {
    expect(isBlank({ type: 'doc', content: [{ type: 'paragraph' }] })).toBe(true)
    expect(isBlank({ type: 'doc' })).toBe(true)
    expect(isBlank({ type: 'doc', content: [p('Due Friday')] })).toBe(false)
    expect(isBlank({ type: 'doc', content: [otherTable] })).toBe(false)
  })
})
