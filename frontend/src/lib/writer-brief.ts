// The writer's brief: instructions for the writer, kept beside the draft and never in it.
// Editors often paste a brief table at the top of an article; this finds one so it can be
// moved out with one click. Nothing moves without that click.
import type { Editor, JSONContent } from '@tiptap/react'
import type { Node as PMNode } from '@tiptap/pm/model'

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

type Found = { from: number; to: number; node: PMNode }

/**
 * A table at the top level of the draft that is a brief: its first cell says so, or the line
 * just above it does (a caption arrives as that line). `pasted` is the table just pasted, found first.
 */
export function findBriefTable(doc: PMNode, pasted?: PMNode | null): Found | null {
  let exact: Found | null = null
  let labelled: Found | null = null
  let before: { node: PMNode; offset: number } | null = null
  doc.forEach((node, offset) => {
    const previous = before
    before = { node, offset }
    if (node.type.name !== 'table') return
    // A caption arrives as a paragraph just above the table. It names the table, so it goes with it.
    const caption = previous?.node.type.name === 'paragraph' && isBriefLabel(previous.node.textContent) ? previous.offset : offset
    const at = { from: caption, to: offset + node.nodeSize, node }
    // The table plugin tidies a pasted table as it goes in, so match on its text as well as the node itself.
    if (!exact && pasted && (node.eq(pasted) || node.textContent === pasted.textContent)) exact = at
    if (!labelled && (caption !== offset || isBriefLabel(node.firstChild?.firstChild?.textContent ?? ''))) labelled = at
  })
  return exact ?? labelled
}

/** True when nothing has been written: no text, no table, no picture. */
export function isBlank(doc: JSONContent): boolean {
  const empty = (n: JSONContent): boolean => n.type !== 'table' && n.type !== 'image' && !n.text?.trim() && (n.content ?? []).every(empty)
  return empty(doc)
}

/** Moves a brief table from the draft to the end of the writer's brief. Returns false if there was none. */
export function moveBriefTable(draft: Editor, writer: Editor, pasted?: PMNode | null): boolean {
  const found = findBriefTable(draft.state.doc, pasted)
  if (!found) return false
  const table = draft.state.doc.slice(found.from, found.to).content.toJSON() as JSONContent[]
  if (isBlank(writer.getJSON())) writer.commands.setContent({ type: 'doc', content: [...table, { type: 'paragraph' }] }, { emitUpdate: true })
  else writer.chain().insertContentAt(writer.state.doc.content.size, table).run()
  draft.chain().deleteRange({ from: found.from, to: found.to }).run()
  return true
}
