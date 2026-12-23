// Short ways to write a draft as the editor stores it.
export type J = { type: string; text?: string; attrs?: Record<string, unknown>; marks?: { type: string; attrs?: Record<string, unknown> }[]; content?: J[] }
export type M = string | [string, Record<string, unknown>]

export const t = (text: string, ...marks: M[]): J => ({
  type: 'text', text,
  ...(marks.length ? { marks: marks.map((m) => (typeof m === 'string' ? { type: m } : { type: m[0], attrs: m[1] })) } : {}),
})
export const a = (href: unknown): M => ['link', { href, target: null, rel: null, class: null, title: null }]
export const br: J = { type: 'hardBreak' }
const inline = (c: (J | string)[]): J[] => c.map((x) => (typeof x === 'string' ? t(x) : x))
export const p = (...c: (J | string)[]): J => ({ type: 'paragraph', content: inline(c) })
export const h = (level: unknown, ...c: (J | string)[]): J => ({ type: 'heading', attrs: { level }, content: inline(c) })
export const li = (...content: J[]): J => ({ type: 'listItem', content })
export const ul = (...content: J[]): J => ({ type: 'bulletList', content })
export const ol = (attrs: Record<string, unknown>, ...content: J[]): J => ({ type: 'orderedList', attrs: { start: 1, type: null, ...attrs }, content })
export const quote = (...content: J[]): J => ({ type: 'blockquote', content })
export const code = (text: string, language: string | null = null): J => ({ type: 'codeBlock', attrs: { language }, content: [t(text)] })
export const hr: J = { type: 'horizontalRule' }
const cell = (type: string) => (content: J | J[] | string, attrs: Record<string, unknown> = {}): J => ({
  type, attrs: { colspan: 1, rowspan: 1, colwidth: null, align: null, ...attrs },
  content: typeof content === 'string' ? [content ? p(content) : { type: 'paragraph' }] : Array.isArray(content) ? content : [content],
})
export const th = cell('tableHeader')
export const td = cell('tableCell')
export const table = (...rows: J[][]): J => ({ type: 'table', content: rows.map((content) => ({ type: 'tableRow', content })) })
export const img = (attrs: Record<string, unknown>): J => ({ type: 'image', attrs: { src: null, alt: null, title: null, caption: null, width: null, align: null, ...attrs } })

export const UPLOAD = '0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10'
export const OTHER = '7d3f2f54-1c1b-4a53-8f0e-5a2b6c7d8e9f'
export const up = (attrs: Record<string, unknown> = {}, id = UPLOAD): J => img({ src: `/api/uploads/${id}`, ...attrs })
export const doc = (...content: J[]): J => ({ type: 'doc', content })
export const titled = (...content: J[]): J => doc(h(1, 'Title'), ...content)
