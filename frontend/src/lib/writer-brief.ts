// The writer's brief: instructions for the writer, kept beside the draft and never in it.
// Editors often paste a brief table at the top of an article; this finds one so it can be
// moved out with one click. Nothing moves without that click.
import { Extension, type Editor, type JSONContent } from '@tiptap/react'
import type { Node as PMNode } from '@tiptap/pm/model'
import { Plugin, PluginKey, type EditorState, type Transaction } from '@tiptap/pm/state'
import type { SaveResult } from './autosave'
import { isUploadArriving } from './image'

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

/** The pasted table, and the caption lines just above it that came in the same paste. */
type Pending = { captions: number[]; table: number }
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

const filled = (node: PMNode) => node.textContent.trim() !== ''
/** A caption line: the caption of a pasted table comes in as a line of its own above it. */
const goesWith = (node: PMNode | undefined) => node?.type.name === 'paragraph' && isBriefLabel(node.textContent)

/**
 * The brief table a paste just put in. It is the paste's first table, and nothing but blank lines
 * and captions may come before it. An empty one offers nothing, so a table after it, such as a
 * price list, is never sent instead. The captions right above it go with it.
 */
function locate(tr: Transaction): Pending | null {
  const [start, end] = inserted(tr)
  const pasted: { node: PMNode; at: number }[] = []
  tr.doc.forEach((node, at) => { if (at >= start && at + node.nodeSize <= end) pasted.push({ node, at }) })
  const i = pasted.findIndex(({ node }) => node.type.name === 'table' && filled(node))
  if (i < 0) return null
  for (let j = 0; j < i; j++) {
    const { node } = pasted[j]!
    // A caption comes wrapped in an empty table, which the table plugin tidies away after the paste.
    const wrapper = node.type.name === 'table' && !filled(node) && goesWith(pasted[j + 1]?.node)
    const blank = node.type.name === 'paragraph' && !filled(node)
    if (!wrapper && !blank && !goesWith(node)) return null
  }
  const before = pasted.slice(0, i)
  const captions: number[] = []
  for (let j = before.length - 1; j >= 0 && goesWith(before[j]!.node); j--) captions.unshift(before[j]!.at)
  return { captions, table: pasted[i]!.at }
}

/**
 * Follows the table and its captions through a change to the draft. A caption stays with the table
 * only while it sits right above it: a line written in between belongs to the article, so it and
 * everything above it stay in the draft.
 */
function follow(tr: Transaction, value: Pending): Pending | null {
  const table = tr.mapping.mapResult(value.table, 1)
  if (table.deleted || tr.doc.nodeAt(table.pos)?.type.name !== 'table') return null
  const kept = value.captions.map((at) => tr.mapping.mapResult(at, 1)).filter((r) => !r.deleted).map((r) => r.pos)
  const captions: number[] = []
  let next = table.pos
  for (let j = kept.length - 1; j >= 0; j--) {
    const at = kept[j]!
    const node = tr.doc.resolve(at).depth === 0 ? tr.doc.nodeAt(at) : null
    if (!node || at + node.nodeSize !== next || !goesWith(node)) break
    captions.unshift(at)
    next = at
  }
  return { captions, table: table.pos }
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
            return follow(tr, value)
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
  return pending && table ? { from: pending.captions[0] ?? pending.table, to: pending.table + table.nodeSize } : null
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
  const moving = draft.state.doc.slice(range.from, range.to).content
  const content = moving.toJSON() as JSONContent[]
  const written = writer.state.doc
  const next = withContent(writer.getJSON(), content)
  // Nothing the person does changes either document while the save is on its way: not typing,
  // and not a command such as Replace All or adding a link, which would otherwise be lost when the
  // save lands. An image that finishes uploading still goes in. The editors stay editable as far as
  // anything else can tell: the screen copies what an editor reports into its settings as it
  // redraws, and a lock that reported read only would stay read only once taken off.
  const lock = new PluginKey('moveLock')
  const locked = new Plugin({ key: lock, filterTransaction: (tr) => !tr.docChanged || isUploadArriving(tr) })
  draft.registerPlugin(locked)
  writer.registerPlugin(locked)
  let result: SaveResult = { ok: false, status: 0 }
  try {
    result = await saveNow(next)
  } finally {
    draft.unregisterPlugin(lock)
    writer.unregisterPlugin(lock)
  }
  if (!result.ok || draft.isDestroyed || writer.isDestroyed) return result
  // What was saved goes on screen only over the writer's brief it was made from. Anything else
  // is kept, with the table added to it, and saved as a change of its own.
  if (writer.state.doc.eq(written)) writer.commands.setContent(next, { emitUpdate: false })
  else writer.commands.setContent(withContent(writer.getJSON(), content))
  // Only the table that was saved leaves the draft, and only a draft that can still be saved:
  // one changed somewhere else meanwhile is read only, and keeps what it shows.
  const moved = pendingBriefTable(draft.state)
  const same = moved && draft.state.doc.slice(moved.from, moved.to).content.eq(moving)
  const tr = draft.state.tr.setMeta(key, null)
  if (moved && same && draft.isEditable) tr.delete(moved.from, moved.to)
  draft.view.dispatch(tr)
  return result
}
