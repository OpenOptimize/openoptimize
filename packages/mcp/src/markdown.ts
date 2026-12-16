// Markdown to the blocks the scorer reads.
//
// This is structure only: it decides which lines are headings, list items,
// quotes, images and paragraphs, and leaves the text alone apart from removing
// markup. It never counts terms or words. The server hands these blocks to
// packages/scorer, the one place that does.
//
// What it understands:
//   # / ## / ### headings              -> h1 / h2 / h3 (#### and deeper -> h3, as the editor does)
//   "- ", "* ", "+ ", "1. ", "1) " items -> li (indented lines carry on the item)
//   "> " lines                          -> quote (a blank "> " line starts a new quote block)
//   ![alt](src)                         -> image (alone on a line or inside a paragraph)
//   ``` or ~~~ fenced code              -> other
//   | table | rows |                    -> other, one block per cell
//   ---, ***, ___                       -> nothing (a rule)
//   anything else                       -> p, with lines up to a blank line joined by spaces
//
// Inline markup is removed so that it is not read as words: links keep their
// text and lose their address, and emphasis and code marks are dropped. HTML,
// footnotes and setext headings are not understood; they read as paragraphs.

export type BlockType = 'h1' | 'h2' | 'h3' | 'p' | 'li' | 'quote' | 'other' | 'image'
export type Block = { type: BlockType; text: string }

const IMAGE = /!\[[^\]]*\]\([^)]*\)/g
const HEADING = /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/
const BULLET = /^ {0,3}(?:[-*+]|\d{1,9}[.)])\s+(.*)$/
const TASK = /^\[[ xX]\]\s+/
const QUOTE = /^ {0,3}>\s?(.*)$/
const FENCE = /^ {0,3}(```|~~~)/
const RULE = /^ {0,3}([-*_])(\s*\1){2,}\s*$/
const TABLE_ROW = /^\s*\|.*\|\s*$/
const TABLE_DIVIDER = /^\s*\|?(\s*:?-+:?\s*\|)+\s*:?-*:?\s*\|?\s*$/

/** Removes inline markup, keeping the words a reader sees. */
export function plainText(text: string): string {
  return (
    text
      .replace(IMAGE, ' ')
      // [text](address) and [text][ref] keep only the text.
      .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/\[([^\]]*)\]\[[^\]]*\]/g, '$1')
      .replace(/<(https?:[^>]+)>/g, '$1')
      .replace(/`+/g, '')
      .replace(/(\*\*|__|~~)(?=\S)(.+?)(?<=\S)\1/g, '$2')
      // Single * or _ only when it wraps words, so snake_case and 2*3 survive.
      .replace(/(^|[^\w*])[*_](?=\S)(.+?)(?<=\S)[*_](?=[^\w*]|$)/g, '$1$2')
      .replace(/\\([\\`*_{}[\]()#+\-.!>|~])/g, '$1')
      .replace(/\s+/g, ' ')
      .trim()
  )
}

const imagesIn = (line: string): number => line.match(IMAGE)?.length ?? 0

const headingType = (hashes: number): BlockType => (hashes === 1 ? 'h1' : hashes === 2 ? 'h2' : 'h3')

/** Splits a Markdown draft into the blocks the scorer reads, in order. */
export function markdownToBlocks(markdown: string): Block[] {
  const out: Block[] = []
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')

  // The block being gathered across lines: a paragraph, a list item or a quote.
  // Asserted so the compiler does not narrow it to null: close() reassigns it.
  let open = null as { type: 'p' | 'li' | 'quote'; lines: string[] } | null
  const close = () => {
    if (!open) return
    const raw = open.lines.join(' ')
    out.push({ type: open.type, text: plainText(raw) })
    for (let i = 0; i < imagesIn(raw); i++) out.push({ type: 'image', text: '' })
    open = null
  }
  const add = (type: 'p' | 'li' | 'quote', text: string) => {
    if (open && open.type === type) open.lines.push(text)
    else {
      close()
      open = { type, lines: [text] }
    }
  }

  let fence: { marker: string; lines: string[] } | null = null

  for (const line of lines) {
    if (fence) {
      if (line.trimStart().startsWith(fence.marker)) {
        out.push({ type: 'other', text: fence.lines.join('\n') })
        fence = null
      } else fence.lines.push(line)
      continue
    }

    const fenceStart = FENCE.exec(line)
    if (fenceStart?.[1]) {
      close()
      fence = { marker: fenceStart[1], lines: [] }
      continue
    }

    if (line.trim() === '') {
      close()
      continue
    }

    if (RULE.test(line)) {
      close()
      continue
    }

    const heading = HEADING.exec(line)
    if (heading?.[1] !== undefined) {
      close()
      const raw = heading[2] ?? ''
      out.push({ type: headingType(heading[1].length), text: plainText(raw) })
      for (let i = 0; i < imagesIn(raw); i++) out.push({ type: 'image', text: '' })
      continue
    }

    const bullet = BULLET.exec(line)
    if (bullet) {
      // Each item is its own block, even when the items run on without a blank line.
      close()
      add('li', (bullet[1] ?? '').replace(TASK, ''))
      continue
    }

    const quote = QUOTE.exec(line)
    if (quote) {
      const inner = quote[1] ?? ''
      if (inner.trim() === '') close()
      else {
        if (open && open.type !== 'quote') close()
        add('quote', inner)
      }
      continue
    }

    if (TABLE_ROW.test(line)) {
      close()
      if (TABLE_DIVIDER.test(line)) continue
      const cells = line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|')
      for (const cell of cells) {
        const text = plainText(cell)
        if (text) out.push({ type: 'other', text })
        for (let i = 0; i < imagesIn(cell); i++) out.push({ type: 'image', text: '' })
      }
      continue
    }

    // An indented line under a list item carries on the item; anything else
    // carries on the open paragraph or quote, or starts a paragraph.
    if (open && (open.type === 'p' || open.type === 'quote' || /^\s/.test(line))) open.lines.push(line.trim())
    else add('p', line.trim())
  }

  if (fence) out.push({ type: 'other', text: fence.lines.join('\n') })
  close()
  return out.filter((b) => b.type === 'image' || b.text !== '')
}
