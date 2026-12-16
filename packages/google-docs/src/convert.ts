import type { DocElement, DocRun, DocSnapshot, TiptapMark, TiptapNode } from './types'

export function safeLink(href: string): boolean {
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(href.replace(/[\u0000-\u0020]/g, ''))
  return !scheme || ['http', 'https', 'mailto', 'tel'].includes(scheme[1]!.toLowerCase())
}

function marksFor(run: DocRun): TiptapMark[] | undefined {
  const marks: TiptapMark[] = []
  if (run.bold) marks.push({ type: 'bold' })
  if (run.italic) marks.push({ type: 'italic' })
  if (run.strike) marks.push({ type: 'strike' })
  if (run.link && safeLink(run.link)) marks.push({ type: 'link', attrs: { href: run.link } })
  return marks.length > 0 ? marks : undefined
}

function inlineNodes(runs: DocRun[]): TiptapNode[] {
  const out: TiptapNode[] = []
  for (const run of runs) {
    if (!run.text) continue
    const marks = marksFor(run)
    const parts = run.text.split(/\r?\n/)
    parts.forEach((part, index) => {
      if (part) {
        out.push(marks ? { type: 'text', text: part, marks } : { type: 'text', text: part })
      }
      if (index < parts.length - 1) {
        out.push({ type: 'hardBreak' })
      }
    })
  }
  return out
}

function imageNodes(count: number | undefined, includeImages: boolean): TiptapNode[] {
  if (!includeImages || !count || count <= 0) return []
  return Array.from({ length: count }, (): TiptapNode => ({ type: 'image' }))
}

function paragraphNode(runs: DocRun[], heading: 0 | 1 | 2 | 3 | 4 | 5 | 6): TiptapNode {
  const content = inlineNodes(runs)
  const base: TiptapNode =
    heading > 0 ? { type: 'heading', attrs: { level: heading } } : { type: 'paragraph' }
  if (content.length > 0) base.content = content
  return base
}

type ListFrame = {
  ordered: boolean
  list: TiptapNode
}

function pushListSequence(
  items: Extract<DocElement, { kind: 'listItem' }>[],
  includeImages: boolean,
  out: TiptapNode[],
): void {
  const stack: ListFrame[] = []

  const openList = (ordered: boolean): ListFrame => {
    const list: TiptapNode = { type: ordered ? 'orderedList' : 'bulletList', content: [] }
    if (stack.length === 0) {
      out.push(list)
    } else {
      const parentList = stack[stack.length - 1]!.list
      const parentItems = parentList.content ?? []
      let hostItem = parentItems[parentItems.length - 1]
      if (!hostItem) {
        hostItem = { type: 'listItem', content: [{ type: 'paragraph' }] }
        parentItems.push(hostItem)
      }
      hostItem.content = [...(hostItem.content ?? []), list]
    }
    const frame = { ordered, list }
    stack.push(frame)
    return frame
  }

  for (const item of items) {
    const depth = Math.max(1, item.nesting + 1)
    while (stack.length > depth) stack.pop()

    if (stack.length === depth && stack[depth - 1]!.ordered !== item.ordered) {
      stack.pop()
    }

    while (stack.length < depth) {
      const ordered = stack.length === depth - 1 ? item.ordered : false
      openList(ordered)
    }

    const p = paragraphNode(item.runs, 0)
    const content: TiptapNode[] = [p, ...imageNodes(item.images, includeImages)]
    const listItem: TiptapNode = { type: 'listItem', content }
    stack[stack.length - 1]!.list.content!.push(listItem)
  }
}

/**
 * Convert a Google Docs snapshot into a Tiptap document.
 * Local scoring passes `includeImages: true` so images count towards structure checks;
 * syncing to OpenOptimize passes `includeImages: false` so unhosted Docs image blobs are omitted.
 */
export function snapshotToDoc(
  snapshot: DocSnapshot,
  opts: { includeImages?: boolean } = {},
): TiptapNode {
  const includeImages = opts.includeImages ?? true
  const out: TiptapNode[] = []
  let pendingList: Extract<DocElement, { kind: 'listItem' }>[] = []

  const flushList = () => {
    if (pendingList.length === 0) return
    pushListSequence(pendingList, includeImages, out)
    pendingList = []
  }

  for (const el of snapshot.elements) {
    if (el.kind === 'listItem') {
      pendingList.push(el)
      continue
    }
    flushList()

    if (el.kind === 'paragraph') {
      const imgs = imageNodes(el.images, includeImages)
      const hasText = el.runs.some((r) => r.text.trim() !== '')
      if (hasText || el.heading > 0 || imgs.length === 0) {
        out.push(paragraphNode(el.runs, el.heading))
      }
      out.push(...imgs)
    } else if (el.kind === 'table') {
      const rows: TiptapNode[] = el.rows.map((row, rowIndex) => ({
        type: 'tableRow',
        content: row.cells.map((cell) => {
          const cellContent = cell.paragraphs.map((runs) => paragraphNode(runs, 0))
          const imgs = imageNodes(cell.images, includeImages)
          if (cellContent.length === 0 && imgs.length === 0) {
            cellContent.push({ type: 'paragraph' })
          }
          return {
            type: rowIndex === 0 ? 'tableHeader' : 'tableCell',
            content: [...cellContent, ...imgs],
          }
        }),
      }))
      if (rows.length > 0) {
        out.push({ type: 'table', content: rows })
      }
    } else if (el.kind === 'hr') {
      out.push({ type: 'horizontalRule' })
    }
  }
  flushList()

  return {
    type: 'doc',
    content: out.length > 0 ? out : [{ type: 'paragraph' }],
  }
}

/** Deterministic key for skipping redundant re-scores when the Doc has not changed. */
export function snapshotFingerprint(snapshot: DocSnapshot): string {
  return JSON.stringify({
    docId: snapshot.docId,
    articleTab: snapshot.articleTab ?? null,
    elements: snapshot.elements,
    imageCount: snapshot.imageCount,
  })
}

const EMPTY_BLOCKS = new Set(['doc', 'paragraph', 'heading', 'hardBreak'])

/**
 * Whether a saved draft has anything a writer would lose if it were replaced. Blank paragraphs and
 * headings are nothing; any other structure, such as a table or list with empty cells, is a
 * template someone made, so it counts even with no text in it.
 */
export function draftHasContent(node: TiptapNode | null | undefined): boolean {
  if (!node) return false
  if (node.type === 'text') return Boolean(node.text?.trim())
  if (!EMPTY_BLOCKS.has(node.type)) return true
  return node.content?.some(draftHasContent) ?? false
}
