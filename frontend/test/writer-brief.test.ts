// @vitest-environment jsdom
import { Editor, type AnyExtension, type JSONContent } from '@tiptap/react'
import { EditorState } from '@tiptap/pm/state'
import { strFromU8, unzipSync } from 'fflate'
import { afterEach, describe, expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { toDocx } from '../src/lib/docx'
import { draftExports } from '../src/lib/export'
import { cleanPaste } from '../src/lib/paste'
import { BriefPaste, isBlank, isBriefLabel, keepBriefTable, moveBriefTable, pendingBriefTable, startsWithBriefTable } from '../src/lib/writer-brief'

const t = (text: string) => ({ type: 'text', text })
const p = (text: string) => ({ type: 'paragraph', ...(text && { content: [t(text)] }) })
const cell = (type: string, text: string) => ({ type, content: [p(text)] })
const row = (type: string, ...cells: string[]) => ({ type: 'tableRow', content: cells.map((c) => cell(type, c)) })
const briefTable = { type: 'table', content: [row('tableHeader', 'Brief', ''), row('tableCell', 'Audience', 'Home bakers on a budget'), row('tableCell', 'Deadline', 'Friday')] }
const otherTable = { type: 'table', content: [row('tableHeader', 'Job', 'Cost'), row('tableCell', 'Clean', '$150')] }
const article = (...before: object[]): JSONContent => ({ type: 'doc', content: [...before, { type: 'heading', attrs: { level: 1 }, content: [t('Sourdough starter')] }, p('Feed the starter with flour.')] })

const editors: Editor[] = []
const make = (content: JSONContent, ...more: AnyExtension[]) => {
  const editor = new Editor({ extensions: [...draftExtensions(), ...more], content })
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

const html = {
  brief: '<table><tr><th>Brief</th><th></th></tr><tr><td>Audience</td><td>Home bakers on a budget</td></tr></table>',
  // The same words as the brief table, set differently: a second paste of it.
  briefBold: '<table><tr><th><b>Brief</b></th><th></th></tr><tr><td><b>Audience</b></td><td>Home bakers on a budget</td></tr></table>',
  captioned: '<table><caption>Writer’s brief</caption><tr><th>Field</th><th>Value</th></tr><tr><td>Tone</td><td>Plain</td></tr></table>',
  other: '<table><tr><th>Job</th><th>Cost</th></tr><tr><td>Clean</td><td>$150</td></tr></table>',
}
const drafting = (content: JSONContent) => {
  const shown: boolean[] = []
  const editor = make(content, BriefPaste.configure({ onPending: (on: boolean) => shown.push(on) }))
  return { editor, shown }
}
/** A paste as the browser hands it over. jsdom has no ClipboardEvent of its own. */
const paste = (editor: Editor, text: string) => {
  const event = new Event('paste') as ClipboardEvent
  Object.defineProperty(event, 'clipboardData', { value: { getData: (type: string) => (type === 'text/html' ? text : '') } })
  editor.view.pasteHTML(text, event)
}
/** Pastes at the end of the draft, as a person would after the last line. */
const pasteAtEnd = (editor: Editor, text: string) => {
  editor.commands.setTextSelection(editor.state.doc.content.size - 1)
  paste(editor, text)
}
const tables = (editor: Editor) => {
  const found: string[] = []
  editor.state.doc.forEach((n) => { if (n.type.name === 'table') found.push(n.textContent) })
  return found
}
const saved = async () => ({ ok: true as const })

describe('BriefPaste', () => {
  it('marks a pasted brief table, and nothing else', () => {
    const { editor, shown } = drafting(article())
    pasteAtEnd(editor, html.other)
    expect(pendingBriefTable(editor.state)).toBeNull()
    pasteAtEnd(editor, html.brief)
    const range = pendingBriefTable(editor.state)
    expect(editor.state.doc.nodeAt(range!.from)?.textContent).toContain('Home bakers')
    expect(shown).toEqual([true])
  })

  it('follows the pasted table as the draft changes above it', () => {
    const { editor } = drafting(article())
    pasteAtEnd(editor, html.brief)
    editor.chain().insertContentAt(0, { type: 'paragraph', content: [t('A new opening line.')] }).run()
    const range = pendingBriefTable(editor.state)!
    expect(editor.state.doc.nodeAt(range.from)?.type.name).toBe('table')
  })

  it('forgets the paste when it is undone', () => {
    const { editor, shown } = drafting(article(briefTable))
    pasteAtEnd(editor, html.brief)
    editor.commands.undo()
    expect(pendingBriefTable(editor.state)).toBeNull()
    expect(shown).toEqual([true, false])
  })

  it('forgets the paste when Keep in draft is chosen', () => {
    const { editor } = drafting(article())
    pasteAtEnd(editor, html.brief)
    keepBriefTable(editor)
    expect(pendingBriefTable(editor.state)).toBeNull()
    expect(tables(editor)).toHaveLength(1)
  })
})

describe('moveBriefTable', () => {
  const emptyWriter = () => make({ type: 'doc', content: [{ type: 'paragraph' }] })

  it('takes the pasted table out of the draft and into an empty writer’s brief', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const writer = emptyWriter()
    expect(await moveBriefTable(draft, writer, saved)).toEqual({ ok: true })
    expect(draft.getText()).not.toContain('Home bakers')
    expect(draft.getText()).toContain('Feed the starter with flour.')
    // A line after the table, so there is somewhere to keep typing.
    expect(writer.getJSON().content?.map((n) => n.type)).toEqual(['table', 'paragraph'])
    expect(pendingBriefTable(draft.state)).toBeNull()
  })

  it('adds it after what the writer’s brief already says', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const writer = make({ type: 'doc', content: [p('Tone: friendly.')] })
    await moveBriefTable(draft, writer, saved)
    expect(writer.getJSON().content?.map((n) => n.type)).toEqual(['paragraph', 'table', 'paragraph'])
    expect(writer.getText()).toContain('Tone: friendly.')
  })

  it('moves the table just pasted, not an older one with the same words', async () => {
    const { editor: draft } = drafting(article(briefTable))
    pasteAtEnd(draft, html.briefBold)
    await moveBriefTable(draft, emptyWriter(), saved)
    // The older table, at the top, stays; the new one, at the end, goes.
    expect(tables(draft)).toHaveLength(1)
    expect(draft.state.doc.firstChild?.type.name).toBe('table')
    expect(draft.state.doc.lastChild?.type.name).not.toBe('table')
  })

  it('moves nothing once the paste is undone', async () => {
    const { editor: draft } = drafting(article(briefTable))
    pasteAtEnd(draft, html.brief)
    draft.commands.undo()
    const writer = emptyWriter()
    expect(await moveBriefTable(draft, writer, saved)).toBeNull()
    expect(tables(draft)).toHaveLength(1)
    expect(isBlank(writer.getJSON())).toBe(true)
  })

  it('takes a caption that came with the paste', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.captioned)
    const writer = emptyWriter()
    await moveBriefTable(draft, writer, saved)
    expect(draft.getText()).not.toContain('Writer’s brief')
    expect(tables(draft)).toHaveLength(0)
    expect(writer.getText()).toContain('Writer’s brief')
    expect(writer.getText()).toContain('Plain')
  })

  it('leaves a line already in the draft where it is, even one that mentions a brief', async () => {
    const { editor: draft } = drafting(article(p('In brief, costs rose.')))
    draft.commands.setTextSelection(draft.state.doc.child(0).nodeSize - 1)
    draft.commands.splitBlock()
    paste(draft, html.brief)
    await moveBriefTable(draft, emptyWriter(), saved)
    expect(draft.getText()).toContain('In brief, costs rose.')
    expect(tables(draft)).toHaveLength(0)
  })

  for (const [why, status] of [['changed somewhere else', 409], ['too long', 413], ['offline', 0]] as const) {
    it(`keeps the table in the draft when the writer’s brief cannot be saved (${why})`, async () => {
      const { editor: draft } = drafting(article())
      pasteAtEnd(draft, html.brief)
      const writer = make({ type: 'doc', content: [p('Tone: friendly.')] })
      const before = writer.getJSON()
      const result = await moveBriefTable(draft, writer, async () => ({ ok: false as const, status }))
      expect(result).toEqual({ ok: false, status })
      expect(draft.getText()).toContain('Home bakers')
      expect(writer.getJSON()).toEqual(before)
      // Still on offer, to try again once the writer's brief can be saved.
      expect(pendingBriefTable(draft.state)).not.toBeNull()
      expect(draft.isEditable).toBe(true)
    })
  }

  it('saves the writer’s brief with the table before it leaves the draft', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const writer = emptyWriter()
    let draftAtSave = ''
    await moveBriefTable(draft, writer, async (doc) => {
      draftAtSave = draft.getText()
      expect(JSON.stringify(doc)).toContain('Home bakers')
      return { ok: true }
    })
    expect(draftAtSave).toContain('Home bakers')
  })

  // Typing is not the only way in: Replace All and the link tool change a document by command.
  it('refuses commands that change either document while the save is on its way, so none is lost', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const writer = make({ type: 'doc', content: [p('Tone: friendly.')] })
    let sent: JSONContent = {}
    const during = { writer: '', replaced: true }
    const result = await moveBriefTable(draft, writer, async (doc) => {
      sent = doc
      const at = textAt(draft, 'budget')
      // What Replace All does: one transaction that rewrites the matches.
      draft.view.dispatch(draft.state.tr.insertText('a tight budget', at.from, at.to))
      during.replaced = draft.getText().includes('tight')
      writer.chain().setTextSelection({ from: 1, to: 5 }).setLink({ href: 'https://example.com' }).run()
      during.writer = JSON.stringify(writer.getJSON())
      return { ok: true }
    })
    expect(result).toEqual({ ok: true })
    expect(during.replaced).toBe(false)
    expect(during.writer).not.toContain('example.com')
    // What is on screen afterwards is what was saved, and the commands work again.
    expect(JSON.stringify(sent)).toContain('Home bakers')
    expect(writer.getText()).toContain('Home bakers')
    expect(JSON.stringify(writer.getJSON())).not.toContain('example.com')
    writer.chain().setTextSelection({ from: 1, to: 5 }).setLink({ href: 'https://example.com' }).run()
    expect(JSON.stringify(writer.getJSON())).toContain('example.com')
  })

  it('keeps a change made to the writer’s brief some other way during the save', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const writer = make({ type: 'doc', content: [p('Tone: friendly.')] })
    await moveBriefTable(draft, writer, async () => {
      // A new state put straight on the view skips every check a transaction goes through.
      const changed = writer.schema.nodeFromJSON({ type: 'doc', content: [p('Tone: plain.')] })
      writer.view.updateState(EditorState.create({ doc: changed, plugins: writer.state.plugins }))
      return { ok: true }
    })
    expect(writer.getText()).toContain('Tone: plain.')
    expect(writer.getText()).toContain('Home bakers')
  })

  it('leaves a draft made read only during the save as it is', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const result = await moveBriefTable(draft, emptyWriter(), async () => {
      // The draft's own autosave was refused meanwhile: it was changed somewhere else.
      draft.setEditable(false, false)
      return { ok: true }
    })
    expect(result).toEqual({ ok: true })
    expect(draft.isEditable).toBe(false)
    // A read-only copy is not changed under the warning that says so.
    expect(draft.getText()).toContain('Home bakers')
  })

  it('leaves article text written between the caption and its table in the draft', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.captioned)
    const caption = blockAt(draft, 'Writer’s brief')
    draft.commands.insertContentAt(caption.end, p('Our prices start at $150.'))
    const writer = emptyWriter()
    await moveBriefTable(draft, writer, saved)
    expect(draft.getText()).toContain('Our prices start at $150.')
    expect(writer.getText()).not.toContain('Our prices')
    expect(writer.getText()).toContain('Plain')
  })

  it('offers nothing when the table captioned Brief is empty, rather than a later table', async () => {
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, `<table><caption>Brief</caption><tr><td></td><td></td></tr></table><p>Our prices:</p>${html.other}`)
    expect(pendingBriefTable(draft.state)).toBeNull()
    expect(await moveBriefTable(draft, emptyWriter(), saved)).toBeNull()
    expect(tables(draft).some((text) => text.includes('$150'))).toBe(true)
  })

  for (const [between, gap] of [['right after it', ''], ['after a blank line', '<p></p>']]) {
    it(`offers nothing when the empty table captioned Brief has a price list ${between}`, async () => {
      const { editor: draft } = drafting(article())
      pasteAtEnd(draft, `<table><caption>Brief</caption><tr><td></td><td></td></tr></table>${gap}${html.other}`)
      expect(pendingBriefTable(draft.state)).toBeNull()
      expect(await moveBriefTable(draft, emptyWriter(), saved)).toBeNull()
    })
  }
})

/** Where some text sits in a document. */
function textAt(editor: Editor, text: string) {
  let found = { from: -1, to: -1 }
  editor.state.doc.descendants((node, pos) => {
    const i = node.isText ? node.text!.indexOf(text) : -1
    if (i >= 0 && found.from < 0) found = { from: pos + i, to: pos + i + text.length }
  })
  return found
}
/** The top-level block that holds some text. */
function blockAt(editor: Editor, text: string) {
  let found = { at: -1, end: -1 }
  editor.state.doc.forEach((node, at) => { if (found.at < 0 && node.textContent.includes(text)) found = { at, end: at + node.nodeSize } })
  return found
}

describe('exports never carry the writer’s brief', () => {
  it('leaves it out of copy, HTML, Markdown and Word', async () => {
    // A pasted brief table, moved out of the draft with one click.
    const { editor: draft } = drafting(article())
    pasteAtEnd(draft, html.brief)
    const writer = make({ type: 'doc', content: [p('Angle: cheap and quick.')] })
    await moveBriefTable(draft, writer, saved)

    const out = draftExports(draft, (src) => `https://oo.example${src}`)
    const word = await toDocx(out.json, { title: 'sourdough starter' })
    const wordXml = strFromU8(unzipSync(new Uint8Array(await word.arrayBuffer()))['word/document.xml']!)
    for (const text of [out.html, out.text, out.markdown, out.page, wordXml]) {
      expect(text).toContain('Feed the starter with flour.')
      for (const instruction of ['Home bakers', 'Audience', 'Angle: cheap']) expect(text).not.toContain(instruction)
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
