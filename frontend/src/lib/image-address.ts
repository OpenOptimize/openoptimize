// Where an uploaded image is seen (decision 0041). The draft keeps `/api/uploads/<id>`,
// which loads only with a session in the image's workspace. A share link sees the image
// through the link, until the link is revoked. A copy or an export carries an address
// that works without a session: a member's lasts until the brief is deleted, a writer's
// until their link is revoked. A writer's never carries the link's token.

const STORED = /^\/api\/uploads\/([^/?#"\s]+)$/
// An upload's id in any form the API takes: hyphens anywhere or none, in braces, or as a URN.
const UUID = '(?:urn:uuid:)?\\{?[0-9a-f](?:-*[0-9a-f]){31}\\}?'
// Any address this install gives an upload: the kept one, one with a key, or one through a link.
const CARRIED = new RegExp(`^/api/(?:uploads/(${UUID})(?:/.*)?|shared/[^/]+/uploads/(${UUID}))$`, 'is')

const here = () => (typeof window === 'undefined' ? null : window.location.origin)

/** Percent-encoding undone, as often as it was applied: the server decodes a path before it routes it. */
const decoded = (text: string) => {
  for (let i = 0; i < 4; i++) {
    const plain = text.replace(/%([0-9a-f]{2})/gi, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)))
    if (plain === text) break
    text = plain
  }
  return text
}

/**
 * The upload an address in the draft points to, or null for any other image. A draft saved
 * before 1.2 can hold a full address from this install: that is the same upload.
 */
export const uploadIdOf = (src: string): string | null => STORED.exec(keptAddress(src))?.[1] ?? null

const canonical = (id: string) => {
  const hex = id.replace(/urn:uuid:|[{}-]/gi, '').toLowerCase()
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

/**
 * The address the draft keeps for an image pasted in. A copy from this install carries a
 * key or a link, which would go on working for whoever later reads this draft; it goes back
 * to the upload's own address, which loads only for those who may see it. An image from
 * anywhere else is kept as it is. The address is read the way the browser would follow it,
 * so no other spelling of the same address gets through.
 */
export function keptAddress(src: string, origin: string | null = here()): string {
  const base = origin ?? 'http://openoptimize.invalid'
  let url: URL
  try {
    url = new URL(src, base)
  } catch {
    return src
  }
  // By host name alone, as the server does: the same host on another port or scheme, or with
  // its trailing dot, is still this install.
  const name = (u: URL) => u.hostname.replace(/\.$/, '')
  if (!/^https?:$/.test(url.protocol) || name(url) !== name(new URL(base))) return src
  const found = CARRIED.exec(decoded(url.pathname))
  const id = found?.[1] ?? found?.[2]
  return id ? `/api/uploads/${canonical(id)}` : src
}

export type ImageAddresses = {
  /** Where this page loads the image from. */
  shown: (src: string) => string
  /** The full address a copy or an export carries. */
  outside: (src: string) => string
  /** Whether a copy of this image would load outside the app yet. Left out where every copy does. */
  knows?: (src: string) => boolean
  /** Whether the upload is one of this brief's own, which is all the featured image can be. Left out where that isn't known. */
  owns?: (id: string) => boolean
}

type Node = { type?: string; attrs?: Record<string, unknown>; content?: Node[] }

/** The uploaded images in a document that a copy would carry without an address outside the app. */
export function unknownImages(doc: Node, addresses: ImageAddresses): string[] {
  const found: string[] = []
  const walk = (node: Node) => {
    const src = node.attrs?.src
    if (node.type === 'image' && typeof src === 'string' && uploadIdOf(src) && addresses.knows && !addresses.knows(src)) found.push(uploadIdOf(src)!)
    node.content?.forEach(walk)
  }
  walk(doc)
  return found
}

/** The image Add image puts in. An address copied from this install goes in as the upload's own, so no key or link is saved. */
export const imageAt = (src: string, alt: string) => ({ type: 'image', attrs: { src: keptAddress(src.trim()), alt: alt.trim() } })

/** Addresses left as the draft keeps them. */
export const keptAddresses: ImageAddresses = { shown: (src) => src, outside: (src) => src }

const trim = (origin: string) => origin.replace(/\/+$/, '')

/**
 * For a member. `images` gives each of the brief's uploads its address outside the app; read
 * each time, so an image uploaded since the page loaded is there too. `listsUploads` is false for
 * those the server gives no such list (a guest): the brief's own images the draft shows are `drafted`. An upload it does not
 * know, such as one pasted from another brief, keeps the in-app address.
 */
export function memberAddresses(origin: string, images: () => Record<string, string>, listsUploads = true, drafted: string[] = []): ImageAddresses {
  return {
    shown: (src) => {
      const id = uploadIdOf(src)
      return id ? `/api/uploads/${id}` : src
    },
    outside: (src) => {
      const id = uploadIdOf(src)
      return id ? trim(origin) + (images()[id] ?? `/api/uploads/${id}`) : src
    },
    owns: (id) => id in images() || (!listsUploads && drafted.some((d) => d.toLowerCase() === id.toLowerCase())),
  }
}

/**
 * For a share link. The page loads each upload through the link. A copy carries the address
 * `images` gives it, made for this link alone, which stops when the link is revoked and holds
 * no token. An upload it does not know keeps the in-app address.
 */
export function linkAddresses(origin: string, token: string, images: () => Record<string, string>): ImageAddresses {
  return {
    shown: (src) => {
      const id = uploadIdOf(src)
      return id ? `/api/shared/${encodeURIComponent(token)}/uploads/${id}` : src
    },
    outside: (src) => {
      const id = uploadIdOf(src)
      const made = id ? images()[id] : undefined
      return made ? trim(origin) + made : src
    },
    knows: (src) => {
      const id = uploadIdOf(src)
      return !id || id in images()
    },
    owns: (id) => id in images(),
  }
}

/** Said wherever a brief is deleted: an image's addresses end with its brief. */
export const DELETE_IMAGES = 'Its images will stop loading everywhere they were pasted, including published pages that still link to them.'

/** Every uploaded image in a piece of HTML, at its address outside the app. */
export const outsideImages = (html: string, outside: ImageAddresses['outside']) =>
  html.replace(/(<img\b[^>]*?\ssrc=")([^"]+)"/g, (whole: string, lead: string, src: string) => {
    const raw = src.replace(/&amp;/g, '&')
    const out = outside(raw)
    return out === raw ? whole : `${lead}${out}"`
  })
