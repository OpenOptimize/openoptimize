import type { Block, BlockType } from './types.ts'

/** The slice of a Tiptap / ProseMirror JSON node this package reads. */
export type PMNode = { type?: string; text?: string; attrs?: { level?: number; [key: string]: unknown } | null; content?: PMNode[] }

/** A text node's share of a block's text: the node is found by child indexes from the document root. */
export type Run = { path: number[]; at: number; length: number }
/** A block that remembers which text nodes its text came from. */
export type SourcedBlock = Block & { runs: Run[] }

/**
 * A node's text, noting each text node it came from. `at` is where this node's text starts in its block.
 * A line break reads as a new line, which the tokeniser treats as a place a phrase cannot cross:
 * with nothing there, the words either side of the break would run together into one.
 */
const textOf = (n: PMNode, path: number[], at: number, runs: Run[]): string => {
  if (n.type === 'hardBreak') return '\n'
  let text = n.text ?? ''
  if (text) runs.push({ path, at, length: text.length })
  ;(n.content ?? []).forEach((c, i) => {
    text += textOf(c, [...path, i], at + text.length, runs)
  })
  return text
}

/**
 * Flatten an editor document into the blocks the scorer reads. The server
 * runs this on the stored document, so a saved score never depends on what a
 * browser claimed the text was.
 */
export function blocksFromDoc(doc: PMNode): Block[] {
  return sourcedBlocksFromDoc(doc).map(({ type, text }) => ({ type, text }))
}

/** The same blocks, each with the text nodes it was read from, so a place in a block can be found in the document. */
export function sourcedBlocksFromDoc(doc: PMNode): SourcedBlock[] {
  const out: SourcedBlock[] = []
  const image = (): SourcedBlock => ({ type: 'image', text: '', runs: [] })
  const block = (type: BlockType, n: PMNode, path: number[]): SourcedBlock => {
    const runs: Run[] = []
    return { type, text: textOf(n, path, 0, runs), runs }
  }
  // An image set inline sits inside a paragraph or heading; it still counts.
  const imagesIn = (n: PMNode) => {
    for (const c of n.content ?? []) {
      if (c.type === 'image') out.push(image())
      else imagesIn(c)
    }
  }
  const walk = (n: PMNode, inside: BlockType | null, path: number[]) => {
    const children = (as: BlockType | null) => (n.content ?? []).forEach((c, i) => walk(c, as, [...path, i]))
    switch (n.type) {
      case 'heading': {
        const level = n.attrs?.level ?? 2
        out.push(block(level === 1 ? 'h1' : level === 2 ? 'h2' : 'h3', n, path))
        imagesIn(n)
        return
      }
      case 'paragraph':
        out.push(block(inside ?? 'p', n, path))
        imagesIn(n)
        return
      case 'listItem':
      case 'taskItem':
        children('li')
        return
      case 'blockquote':
        children('quote')
        return
      case 'image':
        // Counted, not read: alt text is not taken from the ranking pages either.
        out.push(image())
        return
      case 'codeBlock':
        out.push(block('other', n, path))
        return
      case 'tableCell':
      case 'tableHeader':
        // One block for the cell, as the brief builder reads a ranking page's
        // cell: its words and terms count, but it is not a paragraph.
        {
          const runs: Run[] = []
          let text = ''
          ;(n.content ?? []).forEach((c, i) => {
            const part: Run[] = []
            const t = textOf(c, [...path, i], 0, part)
            if (t.trim() === '') return
            if (text) text += ' '
            for (const r of part) runs.push({ ...r, at: r.at + text.length })
            text += t
          })
          out.push({ type: 'other', text, runs })
        }
        imagesIn(n)
        return
      default:
        children(inside)
    }
  }
  walk(doc, null, [])
  return out.filter((b) => b.type === 'image' || b.text.trim() !== '')
}
