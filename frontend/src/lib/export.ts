// Turn the editor's document into Markdown. HTML comes straight from the editor.
import type { Editor, JSONContent } from '@tiptap/react'

// A draft can be saved by anyone holding a share link that can write, so an address
// that would run as code is never written into an export. No scheme means a
// relative address, which is safe.
export function safeLink(href: string): boolean {
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(href.replace(/[\u0000-\u0020]/g, ''))
  return !scheme || ['http', 'https', 'mailto', 'tel'].includes(scheme[1].toLowerCase())
}

const escapeText = (text: string) => text.replace(/([\\`*_[\]])/g, '\\$1')
// A line that starts like a heading, quote, list or rule would turn into one; escape the first character.
const escapeLineStart = (line: string) =>
  line
    .replace(/^(\s*)(\d+)([.)]\s)/, '$1$2\\$3')
    .replace(/^(\s*)(#{1,6}\s|>|[-+]\s|-{3,}\s*$)/, '$1\\$2')

function inline(nodes: JSONContent[] | undefined): string {
  return (nodes ?? [])
    .map((node) => {
      if (node.type === 'hardBreak') return '  \n'
      let text = node.type === 'text' ? node.text ?? '' : inline(node.content)
      const marks = node.marks ?? []
      if (marks.some((m) => m.type === 'code')) return `\`${text.replace(/`/g, '\\`')}\``
      text = escapeText(text)
      if (!text.trim()) return text
      // Markers must hug the words, so move any outer spaces outside them.
      const [, lead, core, trail] = /^(\s*)([\s\S]*?)(\s*)$/.exec(text)!
      let out = core!
      for (const mark of marks) {
        if (mark.type === 'bold') out = `**${out}**`
        else if (mark.type === 'italic') out = `*${out}*`
        else if (mark.type === 'strike') out = `~~${out}~~`
        else if (mark.type === 'highlight') out = `==${out}==`
        else if (mark.type === 'link' && typeof mark.attrs?.href === 'string' && safeLink(mark.attrs.href)) out = `[${out}](${mark.attrs.href})`
      }
      return `${lead}${out}${trail}`
    })
    .join('')
}

// An uploaded image is kept by a path on this install. Outside the app that path
// means nothing, so anything that leaves carries the full address. `origin`
// is set for the length of one Markdown export.
let origin = ''
const UPLOADED = '/api/uploads/'
export const absolute = (src: string, from: string) => (from && src.startsWith(UPLOADED) ? from.replace(/\/+$/, '') + src : src)
export const absoluteImages = (html: string, from: string) => (from ? html.replaceAll(`src="${UPLOADED}`, `src="${from.replace(/\/+$/, '')}${UPLOADED}`) : html)

const indent = (text: string, pad: string) => text.split('\n').map((line, i) => (i === 0 || !line ? line : pad + line)).join('\n')

function block(node: JSONContent): string {
  switch (node.type) {
    case 'heading':
      return `${'#'.repeat(Number(node.attrs?.level ?? 2))} ${inline(node.content)}`
    case 'paragraph':
      return escapeLineStart(inline(node.content))
    case 'bulletList':
      return (node.content ?? []).map((item) => `- ${indent(blocks(item.content, '\n'), '  ')}`).join('\n')
    case 'orderedList': {
      const start = Number(node.attrs?.start ?? 1)
      return (node.content ?? []).map((item, i) => {
        const mark = `${start + i}. `
        return `${mark}${indent(blocks(item.content, '\n'), ' '.repeat(mark.length))}`
      }).join('\n')
    }
    case 'blockquote':
      return blocks(node.content).split('\n').map((line) => (line ? `> ${line}` : '>')).join('\n')
    case 'codeBlock':
      return `\`\`\`${typeof node.attrs?.language === 'string' ? node.attrs.language : ''}\n${(node.content ?? []).map((n) => n.text ?? '').join('')}\n\`\`\``
    case 'horizontalRule':
      return '---'
    case 'table': {
      // A cell is one line in Markdown: its paragraphs are joined with line breaks and its pipes escaped.
      const cellText = (cell: JSONContent) => (cell.content ?? []).map((n) => (n.type === 'paragraph' || n.type === 'heading' ? inline(n.content) : block(n).replace(/\n+/g, ' '))).filter((t) => t.trim() !== '').join('<br>').replace(/\|/g, '\\|')
      const rows = (node.content ?? []).map((row) => (row.content ?? []).map(cellText))
      const width = Math.max(0, ...rows.map((r) => r.length))
      if (!width) return ''
      const line = (cells: string[]) => `| ${Array.from({ length: width }, (_, i) => cells[i] ?? '').join(' | ')} |`
      // Markdown tables need a header: without a header row the first row is used.
      return [line(rows[0]!), line(Array<string>(width).fill('---')), ...rows.slice(1).map(line)].join('\n')
    }
    case 'image': {
      const src = typeof node.attrs?.src === 'string' && safeLink(node.attrs.src) ? absolute(node.attrs.src, origin) : ''
      const alt = typeof node.attrs?.alt === 'string' ? node.attrs.alt : ''
      const caption = typeof node.attrs?.caption === 'string' && node.attrs.caption.trim() ? `\n*${escapeText(node.attrs.caption.trim())}*` : ''
      return src ? `![${escapeText(alt)}](${src.replace(/[()\s]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0')}`)})${caption}` : ''
    }
    default:
      return node.content ? blocks(node.content) : ''
  }
}

const blocks = (nodes: JSONContent[] | undefined, gap = '\n\n') => (nodes ?? []).map(block).filter((text) => text !== '').join(gap)

/** The SEO title and meta description written beside the draft. */
export type Head = { title: string; description: string }

// A JSON string is a valid YAML double-quoted string, so any title survives the trip.
const yaml = (text: string) => JSON.stringify(text)

/**
 * `from` is this install's address, for uploaded images; without it they keep
 * their path. The SEO title and meta description, when written, go in front matter.
 */
export function toMarkdown(doc: JSONContent, from = '', head?: Head): string {
  origin = from
  try {
    const title = head?.title.trim() ?? ''
    const description = head?.description.trim() ?? ''
    const front = title || description
      ? `---\n${title ? `title: ${yaml(title)}\n` : ''}${description ? `description: ${yaml(description)}\n` : ''}---\n\n`
      : ''
    return `${front}${blocks(doc.content)}\n`
  } finally {
    origin = ''
  }
}

const escapeHtml = (text: string) => text.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/** A whole HTML page: the editor's HTML as its body, the SEO title as its title and the description as its meta tag. */
export function toHtml(body: string, head: Head, from = ''): string {
  const title = head.title.trim()
  const description = head.description.trim()
  return [
    '<!DOCTYPE html>',
    '<html>',
    '<head>',
    '<meta charset="utf-8">',
    ...(title ? [`<title>${escapeHtml(title)}</title>`] : []),
    ...(description ? [`<meta name="description" content="${escapeHtml(description)}">`] : []),
    '</head>',
    '<body>',
    absoluteImages(body, from),
    '</body>',
    '</html>',
    '',
  ].join('\n')
}

export const fileName = (keyword: string, ext: string) =>
  `${keyword.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'draft'}.${ext}`

export function download(name: string, data: string | Blob, type: string): void {
  const url = URL.createObjectURL(typeof data === 'string' ? new Blob([data], { type: `${type};charset=utf-8` }) : data)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}

/**
 * Everything the export menu hands out, read from the draft's editor and nothing else. The
 * writer's brief lives in its own editor beside the draft, so it cannot end up in an export.
 */
export function draftExports(editor: Pick<Editor, 'getHTML' | 'getText' | 'getJSON'>, from: string, head: Head = { title: '', description: '' }) {
  const json = editor.getJSON()
  return {
    json,
    html: absoluteImages(editor.getHTML(), from),
    text: editor.getText({ blockSeparator: '\n\n' }),
    markdown: toMarkdown(json, from, head),
    page: toHtml(editor.getHTML(), head, from),
  }
}
