// Showing the brief's terms in the draft. Where a term is used comes from the
// scorer (`locate`), the same code that counts it for the score: nothing here
// decides what matches. This file only turns the scorer's answer into marks.
import { locate, type Brief, type PMNode, type Status } from '@openoptimize/scorer'
import { Extension } from '@tiptap/react'
import type { Node } from '@tiptap/pm/model'
import { Plugin, PluginKey, type EditorState, type Transaction } from '@tiptap/pm/state'
import { Decoration, DecorationSet, type EditorView } from '@tiptap/pm/view'

/** One use of a term in the draft. `term` is its index in the brief. */
export type Shown = { term: number; from: number; to: number }
export type TermsState = {
  brief: Brief | null
  /** Each term's state, by index, for the colour of its marks. */
  status: Status[]
  /** Mark every term, or only the one in focus. */
  all: boolean
  /** The term being stepped through, and which of its uses is current. */
  focus: number | null
  index: number
  uses: Shown[]
  marks: DecorationSet
}
type Change = Partial<Pick<TermsState, 'brief' | 'status' | 'all' | 'focus' | 'index' | 'uses'>>

const empty: TermsState = { brief: null, status: [], all: false, focus: null, index: 0, uses: [], marks: DecorationSet.empty }
export const termsKey = new PluginKey<TermsState>('terms')
export const termsOf = (state: EditorState): TermsState => termsKey.getState(state) ?? empty
// Setting decorations must not make Tiptap append a paragraph and save a new draft.
export function setTerms(tr: Transaction, change: Change): Transaction {
  if (!tr.docChanged) tr.setMeta('skipTrailingNode', true)
  return tr.setMeta(termsKey, change)
}

// Typing moves the marks along with the text at once; the terms are looked for again after this pause.
const LOOK_AGAIN_AFTER = 150

/** Where a text node starts, from the child indexes that lead to it. */
export function startOf(doc: Node, path: number[]): number | null {
  let node = doc
  let inside = 0
  let before = 0
  for (const index of path) {
    if (index >= node.childCount) return null
    before = inside
    for (let k = 0; k < index; k++) before += node.child(k).nodeSize
    node = node.child(index)
    inside = before + 1
  }
  return node.isText ? before : null
}

/** Every use of every brief term in the document, as the scorer finds them. */
export function usesIn(doc: Node, brief: Brief): Shown[] {
  const out: Shown[] = []
  for (const use of locate(brief, doc.toJSON() as PMNode)) {
    const first = use.pieces[0]!
    const last = use.pieces[use.pieces.length - 1]!
    const a = startOf(doc, first.path)
    const b = startOf(doc, last.path)
    if (a === null || b === null) continue
    out.push({ term: use.term, from: a + first.from, to: b + last.to })
  }
  return out
}

const wanted = (s: Pick<TermsState, 'brief' | 'all' | 'focus'>) => s.brief !== null && (s.all || s.focus !== null)
const usesOf = (s: TermsState, term: number) => s.uses.filter((u) => u.term === term)

function marksFor(doc: Node, s: TermsState): DecorationSet {
  const current = s.focus === null ? undefined : usesOf(s, s.focus)[s.index]
  const shown = s.all ? s.uses : s.uses.filter((u) => u.term === s.focus)
  return DecorationSet.create(doc, shown.map((u) => {
    const state = s.status[u.term] === 'low' || s.status[u.term] === 'over' ? s.status[u.term] : 'ok'
    return Decoration.inline(u.from, u.to, { class: `term term-${state}${u.term === s.focus ? ' term-focus' : ''}${u === current ? ' term-current' : ''}` })
  }))
}

/**
 * Show one term's uses and move to the next or the previous one; `null` stops
 * showing it. Says which use is current and how many there are.
 */
export function showTerm(view: EditorView, term: number | null, step: -1 | 0 | 1): { at: number; of: number } {
  if (term === null) {
    if (termsOf(view.state).focus !== null) view.dispatch(setTerms(view.state.tr, { focus: null, index: 0 }))
    return { at: 0, of: 0 }
  }
  const was = termsOf(view.state)
  view.dispatch(setTerms(view.state.tr, { focus: term, index: was.focus === term ? was.index + step : 0 }))
  const now = termsOf(view.state)
  const of = usesOf(now, term).length
  view.dom.querySelector('.term-current')?.scrollIntoView({ block: 'center' })
  return { at: of ? now.index + 1 : 0, of }
}

export const TermMarks = Extension.create({
  name: 'termMarks',
  addProseMirrorPlugins() {
    return [
      new Plugin<TermsState>({
        key: termsKey,
        state: {
          init: () => empty,
          apply(tr, prev) {
            const change = tr.getMeta(termsKey) as Change | undefined
            if (!change && !tr.docChanged) return prev
            const next: TermsState = { ...prev, ...change }
            if (!wanted(next)) return { ...next, index: 0, uses: [], marks: DecorationSet.empty }
            if (!change) {
              // Typing: carry the marks along with the text. The view looks for the terms again shortly.
              const uses = prev.uses.flatMap((u) => {
                const from = tr.mapping.map(u.from, 1)
                const to = tr.mapping.map(u.to, -1)
                return from < to ? [{ ...u, from, to }] : []
              })
              return { ...next, uses, marks: prev.marks.map(tr.mapping, tr.doc) }
            }
            // Turned on, a different brief, or an edit that arrived with a change: look now.
            if (!change.uses && (!wanted(prev) || next.brief !== prev.brief || tr.docChanged)) next.uses = usesIn(tr.doc, next.brief!)
            const count = next.focus === null ? 0 : usesOf(next, next.focus).length
            // Stepping past either end wraps round.
            next.index = count ? ((next.index % count) + count) % count : 0
            return { ...next, marks: marksFor(tr.doc, next) }
          },
        },
        props: {
          decorations: (state) => termsOf(state).marks,
        },
        view() {
          let timer: number | undefined
          return {
            update(view, before) {
              if (view.state.doc === before.doc || !wanted(termsOf(view.state))) return
              window.clearTimeout(timer)
              timer = window.setTimeout(() => {
                if (view.isDestroyed) return
                const now = termsOf(view.state)
                if (!wanted(now)) return
                view.dispatch(setTerms(view.state.tr, { uses: usesIn(view.state.doc, now.brief!) }).setMeta('addToHistory', false))
              }, LOOK_AGAIN_AFTER)
            },
            destroy: () => window.clearTimeout(timer),
          }
        },
      }),
    ]
  },
})
