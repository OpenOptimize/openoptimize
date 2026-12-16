// The writer's brief: instructions for the writer, kept beside the draft and never in it.
// Editors often paste a brief table at the top of an article; this finds one so it can be
// moved out with one click. Nothing moves without that click.
import { Extension, type Editor, type JSONContent } from '@tiptap/react'
import type { Node as PMNode } from '@tiptap/pm/model'
import { Plugin, PluginKey, type EditorState, type Transaction } from '@tiptap/pm/state'
import type { SaveResult } from './autosave'

/** A label such as "Brief", "Brief:" or "Writer's brief". Long text that happens to use the word is not one. */
export function isBriefLabel(text: string): boolean {
  const label = text.replace(/\s+/g, ' ').trim()
  return label.length > 0 && label.length <= 40 && /(^|[^a-z])brief([^a-z]|$)/i.test(label)
}

const SKIP = new Set(['META', 'STYLE', 'SCRIPT', 'LINK', 'TITLE', 'BR'])
const hasText = (el: Element) => (el.textContent ?? '').replace(/[\s ]/g, '') !== ''

/** The first thing in pasted HTML that holds anything, looking inside the wrappers word processors add. */
function firstBlock(parent: Element): Element | null {
  for (const el of [...parent.children]) {
    if (SKIP.has(el.tagName)) continue
    if (el.tagName === 'TABLE') return el
    if (!hasText(el) && !el.querySelector('img, table')) continue
    // Google Docs wraps the whole paste in a <b>; pages wrap it in <div>s.
    if (['B', 'DIV', 'SECTION', 'ARTICLE', 'MAIN', 'SPAN'].includes(el.tagName)) return firstBlock(el) ?? el
    return el
  }
  return null
}

/** Whether pasted HTML starts with a table whose caption or first cell says it is a brief. */
export function startsWithBriefTable(html: string): boolean {
  if (!html) return false
  const body = new DOMParser().parseFromString(html, 'text/html').body
  const table = firstBlock(body)
  if (table?.tagName !== 'TABLE') return false
  const caption = table.querySelector('caption')?.textContent ?? ''
  const first = table.querySelector('th, td')?.textContent ?? ''
  return isBriefLabel(caption) || isBriefLabel(first)
}

/** True when nothing has been written: no text, no table, no picture. */
export function isBlank(doc: JSONContent): boolean {
  const empty = (n: JSONContent): boolean => n.type !== 'table' && n.type !== 'image' && !n.text?.trim() && (n.content ?? []).every(empty)
  return empty(doc)
}

type Pending = { from: number; table: number }
const key = new PluginKey<Pending | null>('briefPaste')

/** Where the content of a transaction's steps ended up in its final document. */
function inserted(tr: Transaction): [number, number] {
  let start = Infinity
  let end = -Infinity
  tr.steps.forEach((step, i) => {
    const rest = tr.mapping.slice(i + 1)
    step.getMap().forEach((_from, _to, newFrom, newTo) => {
      start = Math.min(start, rest.map(newFrom, -1))
      end = Math.max(end, rest.map(newTo, 1))
    })
  })
  return [start, end]
}

/**
 * The brief table a paste just put in: the first table with words in it among the blocks that
 * came wholly from the paste. A caption arrives as a line above the table (sometimes after an empty
 * table); those go with it only if they came in the same paste, so nothing already written moves.
 */
function locate(tr: Transaction): Pending | null {
  const [start, end] = inserted(tr)
  const blocks: { node: PMNode; at: number }[] = []
  tr.doc.forEach((node, at) => { if (at >= start && at + node.nodeSize <= end) blocks.push({ node, at }) })
  const i = blocks.findIndex(({ node }) => node.type.name === 'table' && node.textContent.trim() !== '')
  if (i < 0) return null
  let first = i
  for (let j = i - 1; j >= 0; j--) {
    const { node, at } = blocks[j]!
    const touching = at + node.nodeSize === blocks[j + 1]!.at
    const goesWith = (node.type.name === 'table' && node.textContent.trim() === '') || (node.type.name === 'paragraph' && isBriefLabel(node.textContent))
    if (!touching || !goesWith) break
    first = j
  }
  return { from: blocks[first]!.at, table: blocks[i]!.at }
}

/**
 * Watches the draft for a pasted brief table and remembers where it is while the draft changes.
 * Undoing the paste, or deleting the table, forgets it, so the offer to move it goes too.
 */
export const BriefPaste = Extension.create<{ onPending: (on: boolean) => void }>({
  name: 'briefPaste',
  addOptions: () => ({ onPending: () => {} }),
  addProseMirrorPlugins() {
    const options = this.options
    let expecting = false
    return [
      new Plugin<Pending | null>({
        key,
        state: {
          init: () => null,
          apply(tr, value) {
            const meta = tr.getMeta(key) as Pending | null | undefined
            if (meta !== undefined) return meta
            if (expecting && tr.getMeta('uiEvent') === 'paste') {
              expecting = false
              return locate(tr)
            }
            if (!value || !tr.docChanged) return value
            const table = tr.mapping.mapResult(value.table, 1)
            if (table.deleted || tr.doc.nodeAt(table.pos)?.type.name !== 'table') return null
            // The table plugin tidies away the empty table a caption leaves behind; the caption still goes.
            return { from: Math.min(tr.mapping.map(value.from, 1), table.pos), table: table.pos }
          },
        },
        props: {
          handlePaste: (_view, event) => {
            expecting = startsWithBriefTable(event.clipboardData?.getData('text/html') ?? '')
            return false
          },
        },
        view: () => ({
          update: (view, before) => {
            const on = key.getState(view.state) != null
            if (on !== (key.getState(before) != null)) options.onPending(on)
          },
        }),
      }),
    ]
  },
})

/** The pasted brief table still waiting for an answer, with any caption that came with it. */
export function pendingBriefTable(state: EditorState): { from: number; to: number } | null {
  const pending = key.getState(state)
  const table = pending && state.doc.nodeAt(pending.table)
  return pending && table ? { from: pending.from, to: pending.table + table.nodeSize } : null
}

/** The person chose to keep the table in the draft. */
export function keepBriefTable(editor: Editor) {
  editor.view.dispatch(editor.state.tr.setMeta(key, null))
}

/** The writer's brief with this content added: in place of an empty one, else at the end. */
function withContent(writer: JSONContent, content: JSONContent[]): JSONContent {
  return isBlank(writer) ? { type: 'doc', content: [...content, { type: 'paragraph' }] } : { ...writer, content: [...(writer.content ?? []), ...content] }
}

/**
 * Moves the pasted brief table into the writer's brief. The writer's brief is saved with the table
 * first; only once that is kept does the table leave the draft, so a refused save loses nothing.
 * Returns null when there is no pasted table waiting.
 */
export async function moveBriefTable(draft: Editor, writer: Editor, saveNow: (doc: JSONContent) => Promise<SaveResult>): Promise<SaveResult | null> {
  const range = pendingBriefTable(draft.state)
  if (!range) return null
  const content = draft.state.doc.slice(range.from, range.to).content.toJSON() as JSONContent[]
  const next = withContent(writer.getJSON(), content)
  // Nothing changes in either while the save is on its way.
  const editable = [draft.isEditable, writer.isEditable] as const
  draft.setEditable(false, false)
  writer.setEditable(false, false)
  let result: SaveResult = { ok: false, status: 0 }
  try {
    result = await saveNow(next)
  } finally {
    draft.setEditable(editable[0], false)
    // A writer's brief changed somewhere else stays read only.
    writer.setEditable(editable[1] && (result.ok || result.status !== 409), false)
  }
  if (result.ok) {
    writer.commands.setContent(next, { emitUpdate: false })
    const moved = pendingBriefTable(draft.state)
    if (moved) draft.view.dispatch(draft.state.tr.delete(moved.from, moved.to).setMeta(key, null))
  }
  return result
}
