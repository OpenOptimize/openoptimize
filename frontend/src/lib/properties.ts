import type { JSONContent } from '@tiptap/react'
import { uploadIdOf, type ImageAddresses } from './image-address'
import type { PageProperties, PropertiesBody } from './types'

// The server's own limits (decision 0054).
export const EXCERPT_MAX = 1000
export const ALT_MAX = 300

export type FeaturedMode = 'first' | 'none' | 'chosen'

/** The page properties as the screen holds them: what a save sends, never part of the score. */
export type Properties = { excerpt: string; mode: FeaturedMode; image: string | null; alt: string }

export const NO_PROPERTIES: Properties = { excerpt: '', mode: 'first', image: null, alt: '' }

export const propertiesOf = (saved?: PageProperties): Properties =>
  saved
    ? { excerpt: saved.excerpt, mode: saved.featured.mode, image: saved.featured.mode === 'chosen' ? saved.featured.image : null, alt: saved.featured.alt }
    : NO_PROPERTIES

/** What a save sends. `image` goes only with the mode `chosen`, as the server asks. */
export const propertiesBody = (p: Properties): PropertiesBody => ({
  excerpt: p.excerpt,
  // A choice with no image behind it is not a choice yet, and the server would refuse the whole save for it.
  featured: { mode: p.mode === 'chosen' && !p.image ? 'first' : p.mode, ...(p.mode === 'chosen' && p.image ? { image: p.image } : {}), alt: p.alt },
})

/** Whether any property is set, for a reader who sees the pane only when there is something in it. */
export const anySet = (p: Properties, slug: string) => Boolean(p.excerpt.trim() || p.alt.trim() || p.mode !== 'first' || slug)

/** An image the draft shows. `id` is the upload's, or null for an image from another site. */
export type DraftImage = { src: string; id: string | null; alt: string }

type Node = { type?: string; attrs?: Record<string, unknown>; content?: Node[] }

const described = (attrs: Record<string, unknown>) => String(attrs.alt || attrs.title || '').slice(0, ALT_MAX)

/** Every image in the document, in order. */
export function draftImages(doc: JSONContent): DraftImage[] {
  const found: DraftImage[] = []
  const walk = (node: Node) => {
    const src = node.attrs?.src
    if (node.type === 'image' && typeof src === 'string' && src) found.push({ src, id: uploadIdOf(src), alt: described(node.attrs ?? {}) })
    node.content?.forEach(walk)
  }
  walk(doc as Node)
  return found
}

/** The same upload, whatever way its id is spelled. */
const same = (a: string | null, b: string | null) => Boolean(a && b && a.toLowerCase() === b.toLowerCase())

export type Featured = { src: string; shown: string; alt: string; own: boolean }

/**
 * What the featured image comes to, worked out from the draft as it stands, so a change in the
 * text shows at once. `alt` is the writer's, or the image's own description in the draft.
 */
export function featuredOf(p: Properties, doc: JSONContent, addresses: ImageAddresses): Featured | null {
  if (p.mode === 'none') return null
  const images = draftImages(doc)
  if (p.mode === 'chosen' && p.image) {
    const src = `/api/uploads/${p.image}`
    const inText = images.find((i) => same(i.id, p.image))
    return { src, shown: addresses.shown(src), alt: p.alt || inText?.alt || '', own: true }
  }
  const first = images[0]
  return first ? { src: first.src, shown: addresses.shown(first.src), alt: p.alt || first.alt, own: first.id !== null } : null
}

/** The images that can be chosen: the draft's own uploads, once each. Another site's images can't be, as the server holds only its own. */
export function choices(doc: JSONContent, owns?: (id: string) => boolean): DraftImage[] {
  const seen = new Set<string>()
  return draftImages(doc).filter((i) => {
    // An upload of another brief, pasted in, is not the brief's own, and the server refuses it.
    if (!i.id || (owns && !owns(i.id)) || seen.has(i.id.toLowerCase())) return false
    seen.add(i.id.toLowerCase())
    return true
  })
}
