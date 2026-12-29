// @vitest-environment jsdom
import { Editor, type JSONContent } from '@tiptap/react'
import { Plugin } from '@tiptap/pm/state'
import { afterEach, describe, expect, it } from 'vitest'
import { addToCover, covered } from '../src/lib/cover'
import { draftExtensions } from '../src/lib/draft-schema'

const text = (value: string): JSONContent[] => (value ? [{ type: 'text', text: value }] : [])
const p = (value = ''): JSONContent => ({ type: 'paragraph', content: text(value) })
const h = (value: string, level = 2): JSONContent => ({ type: 'heading', attrs: { level }, content: text(value) })
const ul = (...items: string[]): JSONContent => ({ type: 'bulletList', content: items.map((i) => ({ type: 'listItem', content: [p(i)] })) })
// Destroyed after each test: an editor left running reads the page after the test's page has gone.
const editors: Editor[] = []
afterEach(() => editors.splice(0).forEach((editor) => editor.destroy()))
const make = (...content: JSONContent[]) => {
  const editor = new Editor({ extensions: draftExtensions(), content: { type: 'doc', content: content.length ? content : [p()] } })
  editors.push(editor)
  return editor
}

/** The document as one line per block, list items marked, trailing empty lines left off. */
function lines(editor: Editor): string[] {
  const out: string[] = []
  editor.state.doc.descendants((node, _pos, parent) => {
    if (node.isTextblock) out.push(`${node.type.name === 'heading' ? '#'.repeat(node.attrs.level) + ' ' : parent?.type.name === 'listItem' ? '- ' : ''}${node.textContent}`)
  })
  while (out.length && out.at(-1) === '') out.pop()
  return out
}

describe('addToCover', () => {
  it('makes the heading and list in blank instructions, then adds in the order picked', () => {
    const editor = make()
    expect(addToCover(editor, 'How often?')).toBe('added')
    expect(addToCover(editor, 'Ladder safety')).toBe('added')
    expect(lines(editor)).toEqual(['## Cover these', '- How often?', '- Ladder safety'])
  })

  it('puts a new heading after what is written', () => {
    const editor = make(p('Due Friday.'), p())
    addToCover(editor, 'Tools')
    expect(lines(editor)).toEqual(['Due Friday.', '## Cover these', '- Tools'])
  })

  it('reuses a heading the person moved, retitled in case and added to', () => {
    const editor = make(h('COVER THESE:', 3), p('In this order:'), ul('Mine', ''), h('Tone'), ul('Plain'))
    addToCover(editor, 'Tools')
    expect(lines(editor)).toEqual(['### COVER THESE:', 'In this order:', '- Mine', '- Tools', '## Tone', '- Plain'])
  })

  it('makes a new list where the person kept the heading and deleted the list', () => {
    const editor = make(h('Cover these'), h('Tone'), ul('Plain'))
    addToCover(editor, 'Tools')
    expect(lines(editor)).toEqual(['## Cover these', '- Tools', '## Tone', '- Plain'])
  })

  it('keeps the order picked when a note sits between the heading and the list', () => {
    const editor = make(h('Cover these'), { type: 'blockquote', content: [p('Note')] }, ul('First'))
    addToCover(editor, 'Second')
    expect(lines(editor)).toEqual(['## Cover these', 'Note', '- First', '- Second'])
  })

  it('keeps the order picked when a divider sits between the heading and the list', () => {
    const editor = make(h('Cover these'), { type: 'horizontalRule' }, ul('First'))
    addToCover(editor, 'Second')
    expect(lines(editor)).toEqual(['## Cover these', '- First', '- Second'])
  })

  it('does not take a list under a subheading for its own', () => {
    const editor = make(h('Cover these'), h('Links', 3), ul('Theirs'))
    addToCover(editor, 'Tools')
    expect(lines(editor)).toEqual(['## Cover these', '- Tools', '### Links', '- Theirs'])
  })

  it('keeps a divider in instructions that hold no words', () => {
    const editor = make({ type: 'horizontalRule' }, p())
    addToCover(editor, 'Tools')
    expect(editor.state.doc.firstChild!.type.name).toBe('horizontalRule')
    expect(lines(editor)).toEqual(['## Cover these', '- Tools'])
  })

  it('knows a line the person broke in two', () => {
    const editor = make(h('Cover these'), { type: 'bulletList', content: [{ type: 'listItem', content: [{ type: 'paragraph', content: [...text('Ladder'), { type: 'hardBreak' }, ...text('safety')] }] }] })
    expect(addToCover(editor, 'Ladder safety')).toBe('there')
  })

  it('does not add the same line twice, however it is spaced or cased', () => {
    const editor = make()
    addToCover(editor, 'How often?')
    expect(addToCover(editor, '  how   OFTEN? ')).toBe('there')
    expect(lines(editor)).toEqual(['## Cover these', '- How often?'])
    expect([...covered(editor.state.doc)]).toEqual(['how often?'])
  })

  it('counts a line the person wrote under the heading, and not one elsewhere', () => {
    const editor = make(p('Tools'), h('Cover these'), p('Ladders'))
    expect(addToCover(editor, 'Ladders')).toBe('there')
    expect(addToCover(editor, 'Tools')).toBe('added')
  })

  it('puts a line from another site in as plain words on one line', () => {
    const editor = make()
    addToCover(editor, '<b>Bold</b>\n**not**\u0007')
    expect(lines(editor)).toEqual(['## Cover these', '- <b>Bold</b> **not**'])
    expect(addToCover(editor, ' \n ')).toBe('refused')
  })

  it('undoes one line at a time, however quickly they were added', () => {
    const editor = make(p('Due Friday.'))
    addToCover(editor, 'One')
    addToCover(editor, 'Two')
    editor.commands.undo()
    expect(lines(editor)).toEqual(['Due Friday.', '## Cover these', '- One'])
    editor.commands.undo()
    expect(lines(editor)).toEqual(['Due Friday.'])
  })

  it('changes nothing in instructions that are frozen or held still', () => {
    const editor = make(p('Due Friday.'))
    editor.setEditable(false, false)
    expect(addToCover(editor, 'One')).toBe('refused')
    editor.setEditable(true, false)
    editor.registerPlugin(new Plugin({ filterTransaction: (tr) => !tr.docChanged }))
    expect(addToCover(editor, 'One')).toBe('refused')
    expect(lines(editor)).toEqual(['Due Friday.'])
  })
})
