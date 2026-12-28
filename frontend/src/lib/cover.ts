// The "Cover these" list in the writer's instructions, where a person puts questions and headings
// picked from the outline (decision 0099). It is ordinary writing: they can move, edit or delete it.
import type { Editor } from '@tiptap/react'
import { closeHistory } from '@tiptap/pm/history'
import type { Node as PMNode } from '@tiptap/pm/model'
import { isBlank } from './writer-brief'

const HEADING = 'Cover these'

/** A line from another site as it goes into the list: on one line, with no control characters. */
export const tidy = (text: string) => text.replace(/[\s\u0000-\u001f\u007f-\u009f]+/g, ' ').trim()
const same = (text: string) => tidy(text).toLowerCase()
// A line break in a line reads as a space, where textContent would run the words together.
const lineOf = (node: PMNode) => same(node.textBetween(0, node.content.size, ' ', ' '))

const isList = (node: PMNode) => node.type.name === 'bulletList' || node.type.name === 'orderedList'
const isCover = (node: PMNode) => node.type.name === 'heading' && lineOf(node).replace(/ ?:$/, '') === same(HEADING)

type Found = { node: PMNode; pos: number }
type Section = { heading: Found; list: Found | null; rest: PMNode[] }

/** Each "Cover these" heading with what is under it, up to the next heading of its level or higher. */
function sections(doc: PMNode): Section[] {
  const found: Section[] = []
  doc.descendants((node, pos) => {
    if (!isCover(node)) return
    const $pos = doc.resolve(pos)
    const section: Section = { heading: { node, pos }, list: null, rest: [] }
    let at = pos + node.nodeSize
    // The list is the first one there, past the person's own notes but not past a subheading or a
    // divider, so what is picked later still goes after what was picked first.
    let listCanFollow = true
    for (let i = $pos.index() + 1; i < $pos.parent.childCount; i++) {
      const next = $pos.parent.child(i)
      if (next.type.name === 'heading' && next.attrs.level <= node.attrs.level) break
      if (listCanFollow && isList(next)) section.list = { node: next, pos: at }
      if (next.type.name === 'heading' || next.type.name === 'horizontalRule') listCanFollow = false
      section.rest.push(next)
      at += next.nodeSize
    }
    found.push(section)
  })
  return found
}

/** What is already under a "Cover these" heading, as compared: any line there, in the list or not. */
export function covered(doc: PMNode): Set<string> {
  const lines = new Set<string>()
  for (const { rest } of sections(doc)) {
    for (const node of rest) {
      if (node.isTextblock) lines.add(lineOf(node))
      else node.descendants((child) => { if (child.isTextblock) lines.add(lineOf(child)) })
    }
  }
  lines.delete('')
  return lines
}

export const isCovered = (lines: Set<string>, text: string) => lines.has(same(text))

export type Added = 'added' | 'there' | 'refused'

/**
 * Adds a line to the instructions as one change of its own, so it saves and undoes like typing.
 * The editor keeps its place and does not take the focus. 'refused' when the instructions are
 * not taking changes.
 */
export function addToCover(editor: Editor, text: string): Added {
  const { doc, schema, tr } = editor.state
  const line = tidy(text)
  if (!line) return 'refused'
  if (isCovered(covered(doc), line)) return 'there'
  if (!editor.isEditable) return 'refused'
  const item = schema.nodes.listItem!.create(null, schema.nodes.paragraph!.create(null, schema.text(line)))
  const list = () => schema.nodes.bulletList!.create(null, item)
  const section = sections(doc)[0]
  if (section?.list) {
    const { node, pos } = section.list
    const end = pos + node.nodeSize - 1
    const last = node.lastChild!
    // An empty bullet left at the end is filled rather than left as a gap.
    if (last.childCount === 1 && last.textContent === '' && last.firstChild!.content.size === 0) tr.replaceWith(end - last.nodeSize, end, item)
    else tr.insert(end, item)
  } else if (section) {
    tr.insert(section.heading.pos + section.heading.node.nodeSize, list())
  } else {
    const made = [schema.nodes.heading!.create({ level: 2 }, schema.text(HEADING)), list()]
    const last = doc.lastChild
    // Blank means empty paragraphs only: a divider or an empty list holds no words but was put there.
    const blank = isBlank(doc.toJSON()) && doc.content.content.every((node) => node.type.name === 'paragraph')
    if (blank) tr.replaceWith(0, doc.content.size, made)
    // Above the empty line at the end, where the person would carry on writing.
    else tr.insert(doc.content.size - (last && last.type.name === 'paragraph' && !last.content.size ? last.nodeSize : 0), made)
  }
  editor.view.dispatch(closeHistory(tr))
  // Something else can hold the instructions still, such as a table being moved into them.
  return editor.state.doc.eq(doc) ? 'refused' : 'added'
}
