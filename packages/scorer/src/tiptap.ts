import type { Block, BlockType } from './types.ts'

/** The slice of a Tiptap / ProseMirror JSON node this package reads. */
export type PMNode = { type?: string; text?: string; attrs?: { level?: number; [key: string]: unknown } | null; content?: PMNode[] }

const textOf = (n: PMNode): string => (n.text ?? '') + (n.content ?? []).map(textOf).join('')

/**
 * Flatten an editor document into the blocks the scorer reads. The server
 * runs this on the stored document, so a saved score never depends on what a
 * browser claimed the text was.
 */
export function blocksFromDoc(doc: PMNode): Block[] {
  const out: Block[] = []
  // An image set inline sits inside a paragraph or heading; it still counts.
  const imagesIn = (n: PMNode) => {
    for (const c of n.content ?? []) {
      if (c.type === 'image') out.push({ type: 'image', text: '' })
      else imagesIn(c)
    }
  }
  const walk = (n: PMNode, inside: BlockType | null) => {
    switch (n.type) {
      case 'heading': {
        const level = n.attrs?.level ?? 2
        out.push({ type: level === 1 ? 'h1' : level === 2 ? 'h2' : 'h3', text: textOf(n) })
        imagesIn(n)
        return
      }
      case 'paragraph':
        out.push({ type: inside ?? 'p', text: textOf(n) })
        imagesIn(n)
        return
      case 'listItem':
      case 'taskItem':
        for (const c of n.content ?? []) walk(c, 'li')
        return
      case 'blockquote':
        for (const c of n.content ?? []) walk(c, 'quote')
        return
      case 'image':
        // Counted, not read: alt text is not taken from the ranking pages either.
        out.push({ type: 'image', text: '' })
        return
      case 'codeBlock':
        out.push({ type: 'other', text: textOf(n) })
        return
      case 'tableCell':
      case 'tableHeader':
        // One block for the cell, as the brief builder reads a ranking page's
        // cell: its words and terms count, but it is not a paragraph.
        out.push({ type: 'other', text: (n.content ?? []).map(textOf).filter((t) => t.trim() !== '').join(' ') })
        imagesIn(n)
        return
      default:
        for (const c of n.content ?? []) walk(c, inside)
    }
  }
  walk(doc, null)
  return out.filter((b) => b.type === 'image' || b.text.trim() !== '')
}
