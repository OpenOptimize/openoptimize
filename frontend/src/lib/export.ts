// Turn the editor's document into Markdown. HTML comes straight from the editor.
import type { Editor, JSONContent } from '@tiptap/react'
import { keptAddresses, outsideImages, type ImageAddresses } from './image-address'
import { featuredOf, socialImageOf, type Properties } from './properties'

type Outside = ImageAddresses['outside']

// A draft can be saved by anyone holding a share link that can write, so an address
// that would run as code is never written into an export. No scheme means a
// relative address, which is safe.
export function safeLink(href: string): boolean {
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(href.replace(/[\u0000-\u0020]/g, ''))
  return !scheme || ['http', 'https', 'mailto', 'tel'].includes(scheme[1].toLowerCase())
}

export const escapeText = (text: string) => text.replace(/([\\`*_[\]])/g, '\\$1')
// A line that starts like a heading, quote, list or rule would turn into one; escape the first character.
export const escapeLineStart = (line: string) =>
  line
    .replace(/^(\s*)(\d+)([.)]\s)/, '$1$2\\$3')
    .replace(/^(\s*)(#{1,6}\s|>|[-+]\s|-{3,}\s*$)/, '$1\\$2')

// Counted in a loop: a pasted block can hold more runs than a function call can take arguments.
function longestBackticks(text: string): number {
  let longest = 0
  for (const run of text.match(/`+/g) ?? []) longest = Math.max(longest, run.length)
  return longest
}

// A backslash means nothing inside a code span, so the fence is what has to be longer. A space
// each side keeps a backtick at either end off the fence; a reader takes one such space from each
// side, so code that really starts and ends with one is given another to lose.
function codeSpan(code: string): string {
  const fence = '`'.repeat(longestBackticks(code) + 1)
  const pad = /^`|`$/.test(code) || (/^ [\s\S]* $/.test(code) && code.trim()) ? ' ' : ''
  return `${fence}${pad}${code}${pad}${fence}`
}

function inline(nodes: JSONContent[] | undefined): string {
  return (nodes ?? [])
    .map((node) => {
      if (node.type === 'hardBreak') return '  \n'
      let text = node.type === 'text' ? node.text ?? '' : inline(node.content)
      const marks = node.marks ?? []
      if (marks.some((m) => m.type === 'code')) return codeSpan(text)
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

// An uploaded image is kept by a path on this install that needs a session. Anything
// that leaves the app carries the image's address outside it instead (decision 0041).
// `outside` is set for the length of one Markdown export.
let outside: Outside = (src) => src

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
    case 'codeBlock': {
      const code = (node.content ?? []).map((n) => n.text ?? '').join('')
      // Longer than any run of backticks inside, so a line of them can't close the block early.
      const fence = '`'.repeat(Math.max(3, longestBackticks(code) + 1))
      // The language sits on the fence's own line, where a backtick or a line break would break it.
      const language = typeof node.attrs?.language === 'string' ? node.attrs.language.replace(/[`\s]/g, '') : ''
      return `${fence}${language}\n${code}\n${fence}`
    }
    case 'horizontalRule':
      return '---'
    case 'table': {
      // A cell is one line in Markdown: its paragraphs and line breaks are written as <br>, its pipes escaped.
      const cellText = (cell: JSONContent) => (cell.content ?? []).map((n) => (n.type === 'paragraph' || n.type === 'heading' ? inline(n.content).replace(/ {2}\n/g, '<br>') : block(n).replace(/\n+/g, ' '))).filter((t) => t.trim() !== '').join('<br>').replace(/\|/g, '\\|')
      const rows = (node.content ?? []).map((row) => (row.content ?? []).map(cellText))
      const width = Math.max(0, ...rows.map((r) => r.length))
      if (!width) return ''
      const line = (cells: string[]) => `| ${Array.from({ length: width }, (_, i) => cells[i] ?? '').join(' | ')} |`
      // Markdown tables need a header: without a header row the first row is used.
      return [line(rows[0]!), line(Array<string>(width).fill('---')), ...rows.slice(1).map(line)].join('\n')
    }
    case 'image': {
      const src = typeof node.attrs?.src === 'string' && safeLink(node.attrs.src) ? outside(node.attrs.src) : ''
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

/**
 * What an export carries beside the text: the SEO title and meta description, then the page
 * properties. Never a publishing choice, and never in the body (decision 0061).
 * `image` is the featured image's address outside the app, `url` the page's address on the site.
 * The social fields are there only when they were set for themselves (decision 0120).
 * A later field will be `canonical`.
 */
export type Page = Head & { slug?: string; excerpt?: string; image?: string; imageAlt?: string; url?: string; socialTitle?: string; socialDescription?: string; socialImage?: string }

/**
 * The page properties as an export carries them, from the draft as it stands. `host` is the
 * brief's site, when it has one: the page's address is known only with the slug as well.
 */
export function pageOf(meta: Head, slug: string, props: Properties, doc: JSONContent, to: Outside, addresses: ImageAddresses, host?: string): Page {
  const featured = featuredOf(props, doc, addresses)
  // An address that would run as code, from a draft a share link wrote, is left out like it is from the text.
  const image = featured && safeLink(featured.src) ? to(featured.src) : ''
  const social = props.socialImage ? to(socialImageOf(props, doc, addresses)!.src) : ''
  const slugged = slug.trim()
  return {
    title: meta.title,
    description: meta.description,
    ...(slugged ? { slug: slugged } : {}),
    ...(props.excerpt.trim() ? { excerpt: props.excerpt.trim() } : {}),
    ...(image ? { image, ...(featured!.alt.trim() ? { imageAlt: featured!.alt.trim() } : {}) } : {}),
    ...(host && slugged ? { url: `https://${host}/${slugged}` } : {}),
    ...(props.socialTitle.trim() ? { socialTitle: props.socialTitle.trim() } : {}),
    ...(props.socialDescription.trim() ? { socialDescription: props.socialDescription.trim() } : {}),
    ...(social ? { socialImage: social } : {}),
  }
}

/** The properties as name and value pairs, empty ones left out, in the order every export uses. */
export function propertyFields(page: Page): [string, string][] {
  const fields: [string, string | undefined][] = [['slug', page.slug], ['excerpt', page.excerpt], ['image', page.image], ['image_alt', page.imageAlt], ['social_title', page.socialTitle], ['social_description', page.socialDescription], ['social_image', page.socialImage]]
  return fields.filter((f): f is [string, string] => Boolean(f[1]))
}

// A JSON string is a valid YAML double-quoted string, so any title survives the trip.
const yaml = (text: string) => JSON.stringify(text)

/**
 * `to` gives each uploaded image its address outside the app; without it they keep
 * their path. The SEO title and meta description, when written, go in front matter.
 */
export function toMarkdown(doc: JSONContent, to: Outside = keptAddresses.outside, head?: Page): string {
  outside = to
  try {
    const title = head?.title.trim() ?? ''
    const description = head?.description.trim() ?? ''
    const fields = head ? propertyFields(head).map(([name, value]) => `${name}: ${yaml(value)}\n`).join('') : ''
    const front = title || description || fields
      ? `---\n${title ? `title: ${yaml(title)}\n` : ''}${description ? `description: ${yaml(description)}\n` : ''}${fields}---\n\n`
      : ''
    return `${front}${blocks(doc.content)}\n`
  } finally {
    outside = keptAddresses.outside
  }
}

const escapeHtml = (text: string) => text.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/** A whole HTML page: the editor's HTML as its body, the SEO title as its title and the description as its meta tag. */
export function toHtml(body: string, head: Page, to: Outside = keptAddresses.outside): string {
  const title = head.title.trim()
  const description = head.description.trim()
  const shared = head.socialImage ?? head.image
  const meta = (name: string, content: string | undefined, attr = 'name') => (content ? [`<meta ${attr}="${name}" content="${escapeHtml(content)}">`] : [])
  return [
    '<!DOCTYPE html>',
    '<html>',
    '<head>',
    '<meta charset="utf-8">',
    ...(title ? [`<title>${escapeHtml(title)}</title>`] : []),
    ...(description ? [`<meta name="description" content="${escapeHtml(description)}">`] : []),
    // What a shared link shows: its own fields, or else the page's.
    ...meta('og:title', head.socialTitle ?? title, 'property'),
    ...meta('og:description', head.socialDescription ?? description, 'property'),
    ...meta('og:image', shared, 'property'),
    // X takes the rest from the tags above, but shows no large image without being asked.
    ...meta('twitter:card', shared && 'summary_large_image'),
    ...meta('og:url', head.url, 'property'),
    // HTML has no standard tags for the slug and excerpt, so they are named here.
    ...meta('openoptimize:slug', head.slug),
    ...meta('openoptimize:excerpt', head.excerpt),
    '</head>',
    '<body>',
    outsideImages(body, to),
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
 * writer's brief lives in its own editor beside the draft, so it cannot end up in one of the draft's exports.
 */
export function draftExports(editor: Pick<Editor, 'getHTML' | 'getText' | 'getJSON'>, to: Outside, head: Page = { title: '', description: '' }) {
  const json = editor.getJSON()
  return {
    json,
    html: outsideImages(editor.getHTML(), to),
    text: editor.getText({ blockSeparator: '\n\n' }),
    markdown: toMarkdown(json, to, head),
    page: toHtml(editor.getHTML(), head, to),
  }
}
