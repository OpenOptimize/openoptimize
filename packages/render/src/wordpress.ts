// A stored draft as WordPress core blocks. The markup each block needs was checked in a real
// block editor (decisions 0055 and 0066).
//
// The draft is untrusted: a share link can save any JSON as one. So every attribute is
// checked against what it may be, everything else is escaped, and a block's comment only
// ever holds numbers and words from this file.
import { uploadNamedIn, uploadOf } from './address.ts'
import { RenderError } from './error.ts'
import { cleanAddress, escapeAttribute, escapeText, escapeTitle, noEmbeds, oneLine, safeLink } from './text.ts'

/** Where an upload went: WordPress's media id and the image's address there. */
export type Media = { id: number; url: string }
export type Rendered = {
  title: string
  title_html: string
  content: string
  uploads: string[]
  outside_images: string[]
  left_out: { images: string[]; links: string[] }
}

type Node = { type: string; text: string; attrs: Record<string, unknown>; marks: Mark[]; content: Node[] }
type Mark = { type: string; attrs: Record<string, unknown> }

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)
const listOf = (value: unknown): Record<string, unknown>[] => (Array.isArray(value) ? value.filter(isObject) : [])
const stringOf = (value: unknown): string => (typeof value === 'string' ? value : '')
const attrsOf = (value: unknown): Record<string, unknown> => (isObject(value) ? value : {})

/** The draft with every field the type it should be, whatever was saved. */
const read = (raw: Record<string, unknown>): Node => ({
  type: stringOf(raw.type),
  // Only a text node has words of its own. The backend cleans those, and nothing else's.
  text: raw.type === 'text' ? stringOf(raw.text) : '',
  attrs: attrsOf(raw.attrs),
  marks: listOf(raw.marks).map((m) => ({ type: stringOf(m.type), attrs: attrsOf(m.attrs) })),
  content: listOf(raw.content).map(read),
})

/** An attribute that must be a whole number in a range, or nothing. */
const wholeNumber = (value: unknown, min: number, max: number): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max ? value : null
const oneOf = <T extends string>(value: unknown, allowed: readonly T[]): T | null => allowed.find((a) => a === value) ?? null

const ALIGNS = ['left', 'center', 'right'] as const
// The draft keeps HTML's own names for a numbered list's style; the block keeps CSS's.
const LIST_STYLES: Record<string, string> = { a: 'lower-alpha', A: 'upper-alpha', i: 'lower-roman', I: 'upper-roman' }

const TAGS: Record<string, string> = { bold: 'strong', italic: 'em', underline: 'u', strike: 's', highlight: 'mark', code: 'code' }
const INLINE = new Set(['text', 'hardBreak'])
const LISTS = new Set(['bulletList', 'orderedList'])
const CELLS = new Set(['tableHeader', 'tableCell'])

/** `attrs` is built in this file from checked numbers and words, never from the draft's text. */
const block = (name: string, attrs: Record<string, string | number | boolean>, html: string): string => {
  const json = Object.keys(attrs).length ? ` ${JSON.stringify(attrs)}` : ''
  return `<!-- wp:${name}${json} -->\n${html}\n<!-- /wp:${name} -->`
}
const joined = (blocks: string[]): string => blocks.join('\n\n')
const blank = (html: string): boolean => html.replace(/<[^>]*>/g, '').trim() === ''

/** An image's address on another site, or nothing where WordPress could not load it. */
function outsideAddress(src: string): string | null {
  // `https:/host` and `https:host` lead somewhere else on an https page, so they are no one address.
  if (!/^(?:https?:)?\/\/[^/\\]/i.test(src)) return null
  try {
    // A leading // follows the page it is on; the block needs the whole address.
    const url = new URL(src.startsWith('//') ? `https:${src}` : src)
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null
  } catch {
    return null
  }
}

class Renderer {
  readonly uploads = new Set<string>()
  readonly outside = new Set<string>()
  readonly missing = new Set<string>()
  readonly lostImages = new Set<string>()
  readonly lostLinks = new Set<string>()
  private readonly media: Map<string, Media> | null
  private readonly ours: string[]

  /** With no media map this only finds the images: every upload counts as there. */
  constructor(media: Map<string, Media> | null, ours: string[]) {
    this.media = media
    this.ours = ours
  }

  private href(address: string): string | null {
    const clean = cleanAddress(address)
    if (!clean) return null
    const upload = uploadOf(clean, this.ours)
    const named = upload ?? uploadNamedIn(clean, this.ours)
    const to = upload ? this.media?.get(upload)?.url : !named && safeLink(clean) ? clean : undefined
    // The upload's plain path: the address as written may carry its key.
    if (to === undefined) this.lostLinks.add(named ? `/api/uploads/${named}` : address)
    return to ?? null
  }

  /** The tags around a run of text, outermost first. A link is outside the others, and each is there once. */
  private tags(marks: Mark[]): string[] {
    const open: string[] = []
    const link = marks.find((m) => m.type === 'link')
    const href = link ? this.href(stringOf(link.attrs.href)) : null
    if (href) open.push(`<a href="${escapeAttribute(href)}">`)
    for (const { type } of marks) {
      const tag = Object.hasOwn(TAGS, type) ? `<${TAGS[type]}>` : ''
      if (tag && !open.includes(tag)) open.push(tag)
    }
    return open
  }

  /** Text, breaks and marks. An image saved inside text is put in `moved`, to follow it as its own block. */
  private inline(nodes: Node[], moved: string[]): string {
    let html = ''
    let open: string[] = []
    const close = (keep: number) => {
      for (const tag of open.slice(keep).reverse()) html += `</${/^<(\w+)/.exec(tag)![1]}>`
      open = open.slice(0, keep)
    }
    const walk = (node: Node) => {
      if (node.type === 'image') return void moved.push(...this.image(node))
      if (!INLINE.has(node.type)) return node.content.forEach(walk)
      const tags = this.tags(node.marks)
      // Tags shared with the text before stay open, so one link over two styles is one link.
      let shared = 0
      while (shared < tags.length && tags[shared] === open[shared]) shared++
      close(shared)
      for (const tag of tags.slice(shared)) html += tag
      open = tags
      html += node.type === 'hardBreak' ? '<br>' : escapeText(node.text.replace(/[\r\n]+/g, ' '))
    }
    nodes.forEach(walk)
    close(0)
    return html
  }

  private image(node: Node): string[] {
    const src = cleanAddress(stringOf(node.attrs.src))
    const upload = uploadOf(src, this.ours)
    const named = upload ?? uploadNamedIn(src, this.ours)
    const address = named ? null : outsideAddress(src)
    let media: Media | undefined
    if (upload) {
      this.uploads.add(upload)
      media = this.media?.get(upload)
      if (!media) {
        if (this.media) this.missing.add(upload)
        return []
      }
    } else if (address) {
      this.outside.add(address)
    } else {
      this.lostImages.add(named ? `/api/uploads/${named}` : src)
      return []
    }
    const width = wholeNumber(node.attrs.width, 1, 100)
    const align = oneOf(node.attrs.align, ALIGNS)
    const caption = oneLine(stringOf(node.attrs.caption))
    const title = oneLine(stringOf(node.attrs.title))
    const figure = ['wp-block-image', ...(align ? [`align${align}`] : []), ...(media ? ['size-full'] : []), ...(width ? ['is-resized'] : [])]
    const img = [
      `src="${escapeAttribute(media?.url ?? address ?? '')}"`,
      `alt="${escapeAttribute(oneLine(stringOf(node.attrs.alt)))}"`,
      ...(media ? [`class="wp-image-${media.id}"`] : []),
      ...(width ? [`style="width:${width}%;height:auto"`] : []),
      ...(title ? [`title="${escapeAttribute(title)}"`] : []),
    ]
    const attrs = {
      ...(media ? { id: media.id } : {}),
      ...(width ? { width: `${width}%` } : {}),
      ...(media ? { sizeSlug: 'full', linkDestination: 'none' } : {}),
      ...(align ? { align } : {}),
    }
    const under = caption ? `<figcaption class="wp-element-caption">${escapeText(caption)}</figcaption>` : ''
    return [block('image', attrs, `<figure class="${figure.join(' ')}"><img ${img.join(' ')}/>${under}</figure>`)]
  }

  /** A list, and in `moved` what its items hold that a WordPress list can't. */
  private list(node: Node, moved: string[]): string {
    const items: string[] = []
    for (const item of node.content) {
      const lines: string[] = []
      const nested: string[] = []
      const held = moved.length
      // Text saved straight in the item, with no paragraph around it, is one line.
      for (const child of grouped(item.type === 'listItem' ? item.content : [item])) {
        if (LISTS.has(child.type)) {
          const inner = this.list(child, moved)
          if (inner) nested.push(inner)
        } else if (child.type === 'paragraph' || child.type === 'heading') {
          const line = this.inline(child.content, moved)
          if (!blank(line)) lines.push(line)
        } else {
          moved.push(...this.block(child))
        }
      }
      // An item that held only an image has nothing left to show. One the writer left empty stays.
      if (!lines.length && !nested.length && moved.length > held) continue
      items.push(block('list-item', {}, `<li>${lines.join('<br>')}${joined(nested)}</li>`))
    }
    if (!items.length) return ''
    const ordered = node.type === 'orderedList'
    const start = ordered ? wholeNumber(node.attrs.start, -1_000_000, 1_000_000) : null
    const kind = stringOf(node.attrs.type)
    const type = ordered && Object.hasOwn(LIST_STYLES, kind) ? LIST_STYLES[kind]! : null
    const from = start !== null && start !== 1 ? start : null
    const tag = ordered ? 'ol' : 'ul'
    const attrs = { ...(ordered ? { ordered } : {}), ...(type ? { type } : {}), ...(from !== null ? { start: from } : {}) }
    const html = [
      tag,
      ...(from !== null ? [`start="${from}"`] : []),
      ...(type ? [`style="list-style-type:${type}"`] : []),
      'class="wp-block-list"',
    ].join(' ')
    return block('list', attrs, `<${html}>${joined(items)}</${tag}>`)
  }

  private code(node: Node): string {
    const text = node.content.map((n) => wordsOf(n, '\n')).join('')
    return noEmbeds(escapeText(text.replace(/\r\n?/g, '\n')))
  }

  /** A cell's content as lines of text, which is all a WordPress cell holds. */
  private lines(nodes: Node[], moved: string[]): string[] {
    return grouped(nodes).flatMap((node) => {
      switch (node.type) {
        case 'image':
        case 'table':
          moved.push(...this.block(node))
          return []
        case 'horizontalRule':
          return []
        case 'codeBlock':
          return this.code(node).split('\n').filter((line) => line.trim()).map((line) => `<code>${line}</code>`)
        case 'bulletList':
        case 'orderedList': {
          const start = wholeNumber(node.attrs.start, -1_000_000, 1_000_000) ?? 1
          return node.content.flatMap((item, i) => {
            const [first, ...rest] = this.lines(item.content, moved)
            return first === undefined ? [] : [`${node.type === 'orderedList' ? `${start + i}.` : '•'} ${first}`, ...rest]
          })
        }
        case 'paragraph':
        case 'heading': {
          const line = this.inline(node.content, moved)
          return blank(line) ? [] : [line]
        }
        default:
          return this.lines(node.content, moved)
      }
    })
  }

  private table(node: Node): string[] {
    const moved: string[] = []
    const rows = node.content.filter((row) => row.type === 'tableRow' && row.content.some((c) => CELLS.has(c.type)))
    const cell = (c: Node, scope: string) => {
      const colspan = wholeNumber(c.attrs.colspan, 2, 1000)
      const rowspan = wholeNumber(c.attrs.rowspan, 2, 65_534)
      const align = oneOf(c.attrs.align, ALIGNS)
      const tag = c.type === 'tableHeader' ? 'th' : 'td'
      const attrs = [
        ...(align ? [` class="has-text-align-${align}" data-align="${align}"`] : []),
        ...(tag === 'th' && scope ? [` scope="${scope}"`] : []),
        ...(colspan ? [` colspan="${colspan}"`] : []),
        ...(rowspan ? [` rowspan="${rowspan}"`] : []),
      ]
      return `<${tag}${attrs.join('')}>${this.lines(c.content, moved).join('<br>')}</${tag}>`
    }
    const row = (r: Node, scope: string) => `<tr>${r.content.filter((c) => CELLS.has(c.type)).map((c) => cell(c, scope)).join('')}</tr>`
    // A header cell that reaches into the rows below would be cut off at the end of a header section.
    const isHead = (r: Node | undefined) => !!r && r.content.every((c) => c.type === 'tableHeader' && !wholeNumber(c.attrs.rowspan, 2, 65_534))
    const head = isHead(rows[0]) ? rows.slice(0, 1) : []
    const body = rows.slice(head.length)
    if (!rows.length) return []
    const html = [
      ...(head.length ? [`<thead>${head.map((r) => row(r, '')).join('')}</thead>`] : []),
      ...(body.length ? [`<tbody>${body.map((r) => row(r, 'row')).join('')}</tbody>`] : []),
    ].join('')
    return [block('table', {}, `<figure class="wp-block-table"><table class="has-fixed-layout">${html}</table></figure>`), ...moved]
  }

  private block(node: Node): string[] {
    switch (node.type) {
      case 'paragraph': {
        const moved: string[] = []
        const html = this.inline(node.content, moved)
        return [...(blank(html) ? [] : [block('paragraph', {}, `<p>${noEmbeds(html)}</p>`)]), ...moved]
      }
      case 'heading': {
        const moved: string[] = []
        const html = this.inline(node.content, moved)
        const level = wholeNumber(node.attrs.level, 1, 6) ?? 2
        const heading = block('heading', level === 2 ? {} : { level }, `<h${level} class="wp-block-heading">${html}</h${level}>`)
        return [...(blank(html) ? [] : [heading]), ...moved]
      }
      case 'bulletList':
      case 'orderedList': {
        const moved: string[] = []
        const list = this.list(node, moved)
        return [...(list ? [list] : []), ...moved]
      }
      case 'blockquote': {
        const inside = this.blocks(node.content)
        return inside.length ? [block('quote', {}, `<blockquote class="wp-block-quote">${joined(inside)}</blockquote>`)] : []
      }
      case 'codeBlock': {
        const code = this.code(node)
        return code.trim() ? [block('code', {}, `<pre class="wp-block-code"><code>${code}</code></pre>`)] : []
      }
      case 'horizontalRule':
        return [block('separator', {}, '<hr class="wp-block-separator has-alpha-channel-opacity"/>')]
      case 'table':
        return this.table(node)
      case 'image':
        return this.image(node)
      default:
        return this.blocks(node.content)
    }
  }

  blocks(nodes: Node[]): string[] {
    return grouped(nodes).flatMap((node) => this.block(node))
  }
}

/** Text saved with no paragraph around it, given one, so its words are not lost. */
function grouped(nodes: Node[]): Node[] {
  const out: Node[] = []
  let loose: Node | null = null
  for (const node of nodes) {
    if (!INLINE.has(node.type)) {
      loose = null
      out.push(node)
    } else if (loose) {
      loose.content.push(node)
    } else {
      loose = { type: 'paragraph', text: '', attrs: {}, marks: [], content: [node] }
      out.push(loose)
    }
  }
  return out
}

const wordsOf = (node: Node, atBreak: string): string => (node.type === 'hardBreak' ? atBreak : node.text + node.content.map((n) => wordsOf(n, atBreak)).join(''))
const imagesIn = (node: Node): Node[] => node.content.flatMap((n) => (n.type === 'image' ? [n] : imagesIn(n)))

/**
 * `media` is null to find the images only: the content then has no uploads in it. `ours` is
 * this install's host names, from `hostNames`.
 */
export function render(doc: Record<string, unknown>, media: Map<string, Media> | null, ours: string[]): Rendered {
  const nodes = read(doc).content
  const at = nodes.findIndex((n) => n.type === 'heading')
  const title = at < 0 ? '' : oneLine(wordsOf(nodes[at]!, ' '))
  if (!title) {
    throw new RenderError('no_title', 'The draft needs a title. Its first heading becomes the post’s title, so write one at the top.')
  }
  const renderer = new Renderer(media, ours)
  const content = joined(renderer.blocks(nodes.flatMap((n, i) => (i === at ? imagesIn(n) : [n]))))
  if (renderer.missing.size) {
    const missing = [...renderer.missing]
    throw new RenderError('missing_uploads', `${missing.length === 1 ? 'An image' : `${missing.length} images`} in the draft ${missing.length === 1 ? 'is' : 'are'} not in the WordPress media library yet.`, missing)
  }
  return {
    title,
    title_html: escapeTitle(title),
    content,
    uploads: [...renderer.uploads],
    outside_images: [...renderer.outside],
    left_out: { images: [...renderer.lostImages], links: [...renderer.lostLinks] },
  }
}
