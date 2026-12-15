// @vitest-environment jsdom
import { Editor } from '@tiptap/react'
import { afterEach, describe, expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { Find, findIn, replaceAll, replaceOne, setFind, stateOf } from '../src/lib/find'

// Closed after each test: an editor left open can run a timer after the test environment has gone.
const open: Editor[] = []
afterEach(() => {
  for (const editor of open.splice(0)) editor.destroy()
})
const draft = () => {
  const editor = new Editor({
    extensions: [...draftExtensions(), Find],
    content: '<h2>Gutter cleaning</h2><p>A gutter <strong>clean</strong>ing costs less than a new Gutter.</p><p>gut</p><p>ter</p>',
  })
  open.push(editor)
  return editor
}

describe('find and replace', () => {
  it('finds text whatever its formatting, and not across paragraphs', () => {
    const editor = draft()
    const found = findIn(editor.state.doc, 'cleaning', false)
    expect(found.map((f) => editor.state.doc.textBetween(f.from, f.to))).toEqual(['cleaning', 'cleaning'])
    expect(findIn(editor.state.doc, 'gutter', false)).toHaveLength(3)
    expect(findIn(editor.state.doc, 'Gutter', true)).toHaveLength(2)
  })

  it('steps through matches and wraps round', () => {
    const editor = draft()
    editor.view.dispatch(setFind(editor.state.tr, { query: 'gutter', index: 0 }))
    editor.view.dispatch(setFind(editor.state.tr, { index: -1 }))
    expect(stateOf(editor.state).index).toBe(2)
    editor.view.dispatch(setFind(editor.state.tr, { index: 3 }))
    expect(stateOf(editor.state).index).toBe(0)
  })

  it('replaces one match, then all the rest in a single undo step', () => {
    const editor = draft()
    editor.view.dispatch(setFind(editor.state.tr, { query: 'gutter', index: 0 }))
    editor.view.dispatch(replaceOne(editor.state, 'Roof')!)
    expect(editor.getText()).toContain('Roof cleaning')
    expect(stateOf(editor.state).found).toHaveLength(2)
    editor.view.dispatch(replaceAll(editor.state, 'roof')!)
    expect(editor.getText({ blockSeparator: ' | ' })).toBe('Roof cleaning | A roof cleaning costs less than a new roof. | gut | ter')
    expect(stateOf(editor.state).found).toHaveLength(0)
    editor.commands.undo()
    expect(findIn(editor.state.doc, 'gutter', false)).toHaveLength(2)
  })
})
