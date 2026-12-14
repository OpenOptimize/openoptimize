// Find and replace inside a draft. Plain text search for the writer's own
// use: it has nothing to do with the brief's terms or the score.
import { Extension } from '@tiptap/react'
import type { Node } from '@tiptap/pm/model'
import { Plugin, PluginKey, type EditorState, type Transaction } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'

export type Found = { from: number; to: number }
export type FindState = { query: string; matchCase: boolean; index: number; found: Found[] }

const empty: FindState = { query: '', matchCase: false, index: 0, found: [] }
export const findKey = new PluginKey<FindState>('find')

/** Every place the text occurs. A match stays inside one block; it never runs from one paragraph into the next. */
export function findIn(doc: Node, query: string, matchCase: boolean): Found[] {
  if (!query) return []
  const out: Found[] = []
  doc.descendants((node, pos) => {
    if (!node.isTextblock) return true
    // The block's text, with the document position of each character.
    let text = ''
    const at: number[] = []
    node.forEach((child, offset) => {
      const start = pos + 1 + offset
      if (child.isText) {
        for (let i = 0; i < child.text!.length; i++) at.push(start + i)
        text += child.text
      } else {
        // Something that is not text (a line break) sits between words; nothing matches across it.
        at.push(start)
        text += '\n'
      }
    })
    const fold = (s: string) => (matchCase ? s : s.toLowerCase())
    // A few letters change length when lower-cased; compare those blocks as written.
    const hay = fold(text).length === text.length ? fold(text) : text
    const needle = hay === text && !matchCase ? query : fold(query)
    for (let i = hay.indexOf(needle); i !== -1; i = hay.indexOf(needle, i + needle.length)) {
      out.push({ from: at[i]!, to: at[i + needle.length - 1]! + 1 })
    }
    return false
  })
  return out
}

export const stateOf = (state: EditorState): FindState => findKey.getState(state) ?? empty

/** Change what is being looked for, or which match is the current one. */
export const setFind = (tr: Transaction, change: Partial<Pick<FindState, 'query' | 'matchCase' | 'index'>>) => tr.setMeta(findKey, change)

/** Replace the current match. The next one becomes current. */
export function replaceOne(state: EditorState, replacement: string): Transaction | null {
  const { found, index } = stateOf(state)
  const hit = found[index]
  if (!hit) return null
  return replacement ? state.tr.insertText(replacement, hit.from, hit.to) : state.tr.delete(hit.from, hit.to)
}

/** Replace every match in one step, so one undo brings them all back. */
export function replaceAll(state: EditorState, replacement: string): Transaction | null {
  const { found } = stateOf(state)
  if (!found.length) return null
  const tr = state.tr
  // Last first, so earlier positions stay true.
  for (const hit of [...found].reverse()) {
    if (replacement) tr.insertText(replacement, hit.from, hit.to)
    else tr.delete(hit.from, hit.to)
  }
  return tr
}

export const Find = Extension.create<{ onOpen: () => void }>({
  name: 'find',
  addOptions: () => ({ onOpen: () => {} }),
  addKeyboardShortcuts() {
    return {
      'Mod-f': () => {
        this.options.onOpen()
        return true
      },
    }
  },
  addProseMirrorPlugins() {
    return [
      new Plugin<FindState>({
        key: findKey,
        state: {
          init: () => empty,
          apply(tr, prev) {
            const change = tr.getMeta(findKey) as Partial<FindState> | undefined
            if (!change && !tr.docChanged) return prev
            const next = { ...prev, ...change }
            const found = findIn(tr.doc, next.query, next.matchCase)
            // Stepping past either end wraps round.
            const index = found.length ? ((next.index % found.length) + found.length) % found.length : 0
            return { ...next, found, index }
          },
        },
        props: {
          decorations(state) {
            const { found, index } = stateOf(state)
            if (!found.length) return null
            return DecorationSet.create(state.doc, found.map((hit, i) => Decoration.inline(hit.from, hit.to, { class: i === index ? 'found found-current' : 'found' })))
          },
        },
      }),
    ]
  },
})
