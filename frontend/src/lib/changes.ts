// What changed between two drafts, word by word. Shown on the newer one, with what was taken out
// put back in as marks that are not part of it.
import type { Node as PMNode } from '@tiptap/pm/model'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'

export type Run<T> = { kind: 'same' | 'added' | 'removed'; items: T[] }

// Past this many comparisons the middle of a change is shown as all removed and all added: slower
// than that, and the page would freeze.
const MOST = 6_000_000

/** The two lists as runs, in order. What is taken out comes before what is put in its place. */
export function runsOf<T>(before: T[], after: T[], key: (item: T) => string): Run<T>[] {
  const a = before.map(key)
  const b = after.map(key)
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start++
  let end = 0
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++
  const runs: Run<T>[] = []
  const put = (kind: Run<T>['kind'], items: T[]) => {
    if (!items.length) return
    const last = runs.at(-1)
    // Not spread: a very long list would be more arguments than a call can take.
    if (last?.kind === kind) last.items = last.items.concat(items)
    else runs.push({ kind, items: [...items] })
  }
  put('same', after.slice(0, start))
  const n = a.length - start - end
  const m = b.length - start - end
  if (n * m > MOST) {
    put('removed', before.slice(start, start + n))
    put('added', after.slice(start, start + m))
  } else if (n || m) {
    // The longest list both share, by the length of what is left of each.
    const width = m + 1
    const left = new Uint32Array((n + 1) * width)
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        left[i * width + j] = a[start + i] === b[start + j] ? left[(i + 1) * width + j + 1]! + 1 : Math.max(left[(i + 1) * width + j]!, left[i * width + j + 1]!)
      }
    }
    let i = 0
    let j = 0
    let added: T[] = []
    let removed: T[] = []
    const flush = () => { put('removed', removed); put('added', added); removed = []; added = [] }
    while (i < n || j < m) {
      if (i < n && j < m && a[start + i] === b[start + j]) {
        flush()
        put('same', [after[start + j]!])
        i++
        j++
      } else if (j >= m || (i < n && left[(i + 1) * width + j]! >= left[i * width + j + 1]!)) removed.push(before[start + i++]!)
      else added.push(after[start + j++]!)
    }
    flush()
  }
  put('same', after.slice(after.length - end))
  return runs
}

// A word, a space between words, or one other character. Scripts written without spaces go a character at a time.
const UNSPACED = String.raw`[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Lao}\p{Script=Khmer}\p{Script=Myanmar}]`
const WORD = String.raw`${UNSPACED}|(?:(?!${UNSPACED})[\p{L}\p{N}\p{M}'’])+`
const PIECE = new RegExp(String.raw`${WORD}|\s+|[^]`, 'gu')
const WORDS = new RegExp(WORD, 'gu')

/** Two pieces of plain text, as runs of text. */
export function textRuns(before: string, after: string): { kind: Run<string>['kind']; text: string }[] {
  const runs = runsOf(before.match(PIECE) ?? [], after.match(PIECE) ?? [], (piece) => piece)
  return joined(runs, (piece) => !piece.trim()).map(({ kind, items }) => ({ kind, text: items.join('') }))
}

/** A lone space left the same between two changes is folded into both, so a rewritten phrase reads as one. */
function joined<T>(runs: Run<T>[], space: (item: T) => boolean): Run<T>[] {
  const out: Run<T>[] = []
  const changed = (run: Run<T> | undefined) => run !== undefined && run.kind !== 'same'
  let removed: T[] = []
  let added: T[] = []
  const flush = () => {
    if (removed.length) out.push({ kind: 'removed', items: removed })
    if (added.length) out.push({ kind: 'added', items: added })
    removed = []
    added = []
  }
  runs.forEach((run, i) => {
    if (run.kind === 'removed') removed = removed.concat(run.items)
    else if (run.kind === 'added') added = added.concat(run.items)
    else if (removed.length && added.length && run.items.every(space) && changed(runs[i + 1])) {
      removed = removed.concat(run.items)
      added = added.concat(run.items)
    } else {
      flush()
      out.push(run)
    }
  })
  flush()
  return out
}

/** A block of text or an image: what a draft is made of once its lists and tables are opened out. */
type Leaf = { node: PMNode; pos: number; text: string; kind: string; whole: string; words?: Set<string> }

/** Every list, cell or quote a block is in, and whether it starts its list item, so a new shape shows as a change. */
function shapeOf(doc: PMNode, pos: number): string {
  const at = doc.resolve(pos)
  return Array.from({ length: at.depth }, (_, i) => `${at.node(i + 1).type.name}${at.node(i + 1).type.name === 'listItem' && at.index(i + 1) ? '+' : ''}`).join('/')
}

function leavesOf(doc: PMNode): Leaf[] {
  const leaves: Leaf[] = []
  doc.descendants((node, pos) => {
    const image = node.type.name === 'image'
    if (!node.isTextblock && !image && !(node.isBlock && node.isLeaf)) return true
    const text = image ? String(node.attrs.src ?? '') : node.textBetween(0, node.content.size, undefined, (n) => (n.type.name === 'hardBreak' ? '\n' : '\ufffc'))
    const level = node.type.name === 'heading' ? String(node.attrs.level) : ''
    leaves.push({ node, pos, text, kind: `${shapeOf(doc, pos)}/${node.type.name}${level}`, whole: JSON.stringify(node.toJSON()) })
    // An image in a line of text is one of the line's characters, and is found as such.
    return false
  })
  return leaves
}

export type Change =
  /** Words put in: a range of the newer draft. */
  | { kind: 'added'; from: number; to: number }
  /** A block or image put in. */
  | { kind: 'added-block'; from: number; to: number }
  /** Words taken out, which stood at `at`. */
  | { kind: 'removed'; at: number; text: string }
  /** A block, image or dividing line taken out, which stood before `at`. */
  | { kind: 'removed-block'; at: number; text: string; what: 'text' | 'image' | 'line' }
  /** Words still there, with other formatting, another link or another kind of block. */
  | { kind: 'restyled'; from: number; to: number }

const isLine = (leaf: Leaf) => leaf.node.type.name === 'horizontalRule'
const isImage = (leaf: Leaf) => leaf.node.type.name === 'image'
const words = (leaf: Leaf) => (leaf.words ??= new Set(leaf.text.toLocaleLowerCase().match(WORDS) ?? []))
// How far on an edited block is looked for, so a whole draft rewritten doesn't compare every block with every other.
const NEAR = 60

/** How much of the longer of two blocks the other shares, from 0 to 1. */
function alike(a: Leaf, b: Leaf): number {
  if (isImage(a) !== isImage(b)) return 0
  if (isImage(a)) return a.text === b.text ? 1 : 0
  const [x, y] = [words(a), words(b)]
  const most = Math.max(x.size, y.size)
  if (!most || Math.min(x.size, y.size) / most < 0.4) return 0
  let shared = 0
  for (const word of x) if (y.has(word)) shared++
  return shared / most
}

/** Every change from `before` to `after`, placed in `after`. */
export function changesOf(before: PMNode, after: PMNode): Change[] {
  const changes: Change[] = []
  const older = leavesOf(before)
  const newer = leavesOf(after)
  const runs = runsOf(older, newer, (leaf) => leaf.text || leaf.kind)
  let o = 0
  let n = 0
  const gone = (leaf: Leaf, at: number) => {
    if (isImage(leaf)) changes.push({ kind: 'removed-block', at, text: String(leaf.node.attrs.alt ?? ''), what: 'image' })
    else if (isLine(leaf)) changes.push({ kind: 'removed-block', at, text: '', what: 'line' })
    else if (leaf.text.trim()) changes.push({ kind: 'removed-block', at, text: leaf.text, what: 'text' })
  }
  const come = (leaf: Leaf) => {
    if (isImage(leaf) || isLine(leaf) || leaf.text.trim()) changes.push({ kind: 'added-block', from: leaf.pos, to: leaf.pos + leaf.node.nodeSize })
  }
  const place = () => newer[n]?.pos ?? after.content.size
  for (let r = 0; r < runs.length; r++) {
    const run = runs[r]!
    if (run.kind === 'same') {
      for (const leaf of run.items) {
        const had = older[o++]!
        n++
        if (had.whole !== leaf.whole || had.kind !== leaf.kind) changes.push({ kind: 'restyled', from: leaf.pos, to: leaf.pos + leaf.node.nodeSize })
      }
      continue
    }
    if (run.kind === 'added') {
      run.items.forEach((leaf) => { come(leaf); n++ })
      continue
    }
    const next = runs[r + 1]
    const added = next?.kind === 'added' ? next.items : []
    if (added.length) r++
    // Blocks that were edited are matched, in order, so only their words show as changed.
    let from = 0
    for (const leaf of added) {
      const ahead = run.items.slice(from, from + NEAR).findIndex((had) => alike(had, leaf) >= 0.4)
      const match = ahead < 0 ? -1 : from + ahead
      if (match < 0) come(leaf)
      else {
        run.items.slice(from, match).forEach((had) => gone(had, place()))
        changes.push(...within(run.items[match]!, leaf))
        from = match + 1
      }
      n++
    }
    run.items.slice(from).forEach((had) => gone(had, place()))
    o += run.items.length
  }
  return changes
}

/** The formatting of each place in a block: its marks, and the details of an image in the line. */
function looksOf(node: PMNode): string[] {
  const looks: string[] = []
  node.forEach((child) => {
    const look = JSON.stringify([child.marks.map((mark) => mark.toJSON()), child.isText ? null : child.attrs])
    for (let i = 0; i < child.nodeSize; i++) looks.push(look)
  })
  return looks
}

/** The words changed inside one block, and whether the formatting of the rest did. */
function within(before: Leaf, after: Leaf): Change[] {
  const restyled: Change = { kind: 'restyled', from: after.pos, to: after.pos + after.node.nodeSize }
  if (isImage(after)) return [restyled]
  const changes: Change[] = []
  const [looked, looks] = [looksOf(before.node), looksOf(after.node)]
  let same = before.kind === after.kind
  let was = 0
  // A block's text and its inline nodes each take one place a character, so an offset in one is an offset in the other.
  let at = after.pos + 1
  for (const { kind, text } of textRuns(before.text, after.text)) {
    if (kind === 'removed') {
      changes.push({ kind, at, text: text.replaceAll('\ufffc', '[image]') })
      was += text.length
    } else {
      if (kind === 'same') {
        const now = at - after.pos - 1
        for (let i = 0; same && i < text.length; i++) same = looked[was + i] === looks[now + i]
        was += text.length
      }
      if (kind === 'added') changes.push({ kind, from: at, to: at + text.length })
      at += text.length
    }
  }
  return same ? changes : [restyled, ...changes]
}

const countWords = (text: string) => text.match(WORDS)?.length ?? 0

/** How much changed, in words, for the line above the page. */
export function summaryOf(changes: Change[], after: PMNode): string {
  let [added, removed, other] = [0, 0, 0]
  for (const change of changes) {
    if (change.kind === 'added' || change.kind === 'added-block') {
      const n = countWords(after.textBetween(change.from, change.to, ' '))
      added += n
      if (!n) other++
    } else if (change.kind === 'restyled' || (change.kind === 'removed-block' && change.what !== 'text')) other++
    else removed += countWords(change.text)
  }
  const n = (count: number, one: string) => `${count.toLocaleString('en-AU')} ${one}${count === 1 ? '' : 's'}`
  const parts = [added && `${n(added, 'word')} added`, removed && `${n(removed, 'word')} removed`, other && `${n(other, 'other change')}`].filter(Boolean)
  return parts.length ? `${parts.join(', ')}.` : 'The draft text is the same.'
}

const removedWords = (text: string) => () => {
  const del = document.createElement('del')
  del.className = 'change-removed'
  del.dataset.change = ''
  del.textContent = text
  return del
}
const removedBlock = (text: string, what: 'text' | 'image' | 'line') => () => {
  const del = document.createElement('del')
  del.className = 'change-removed change-block'
  del.dataset.change = ''
  del.textContent = what === 'image' ? `Image removed${text ? `: ${text}` : ''}` : what === 'line' ? 'Dividing line removed' : text
  return del
}

/** Shows the changes on the newer draft. What was taken out is drawn on the page and is no part of it. */
export function showChanges(changes: Change[]): Plugin {
  const drawn = (doc: PMNode) => DecorationSet.create(doc, changes.map((change) => {
    switch (change.kind) {
      case 'added': return Decoration.inline(change.from, change.to, { nodeName: 'ins', class: 'change-added', 'data-change': '' })
      case 'added-block': return Decoration.node(change.from, change.to, { class: 'change-added-block', 'data-change': '' })
      case 'restyled': return Decoration.node(change.from, change.to, { class: 'change-restyled', 'data-change': '', title: 'The formatting, a link, the place in a list or the image’s details changed.' })
      case 'removed': return Decoration.widget(change.at, removedWords(change.text), { side: -1 })
      case 'removed-block': return Decoration.widget(change.at, removedBlock(change.text, change.what), { side: -1 })
    }
  }))
  return new Plugin({
    key: new PluginKey('changes'),
    state: { init: (_, { doc }) => drawn(doc), apply: (_, set) => set },
    props: { decorations(state) { return this.getState(state) } },
  })
}
