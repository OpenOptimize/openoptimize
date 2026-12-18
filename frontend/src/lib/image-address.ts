// Where an uploaded image is seen (decision 0041). The draft keeps `/api/uploads/<id>`,
// which loads only with a session in the image's workspace. A share link sees the image
// through the link, until the link is revoked. A copy or an export carries an address
// that works without a session: a member's lasts until the brief is deleted, a writer's
// until their link is revoked. A writer's never carries the link's token.

const STORED = /^\/api\/uploads\/([^/?#"\s]+)$/
const UUID = '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
// Any address this install gives an upload: the kept one, one with a key, or one through a link.
const CARRIED = new RegExp(`^/api/(?:uploads/(${UUID})(?:/[^?#]*)?|shared/[^/?#]+/uploads/(${UUID}))(?:[?#].*)?$`)

/** The upload an address in the draft points to, or null for any other image. */
export const uploadIdOf = (src: string): string | null => STORED.exec(src)?.[1] ?? null

const here = () => (typeof window === 'undefined' ? null : window.location.origin)

/**
 * The address the draft keeps for an image pasted in. A copy from this install carries a
 * key or a link, which would go on working for whoever later reads this draft; it goes back
 * to the upload's own address, which loads only for those who may see it. An image from
 * anywhere else is kept as it is.
 */
export function keptAddress(src: string, origin: string | null = here()): string {
  let path = src
  if (/^[a-z][a-z0-9+.-]*:/i.test(src)) {
    let url: URL
    try {
      url = new URL(src)
    } catch {
      return src
    }
    if (!origin || url.origin !== origin) return src
    path = url.pathname + url.search + url.hash
  }
  const found = CARRIED.exec(path)
  const id = found?.[1] ?? found?.[2]
  return id ? `/api/uploads/${id.toLowerCase()}` : src
}

export type ImageAddresses = {
  /** Where this page loads the image from. */
  shown: (src: string) => string
  /** The full address a copy or an export carries. */
  outside: (src: string) => string
}

/** Addresses left as the draft keeps them. */
export const keptAddresses: ImageAddresses = { shown: (src) => src, outside: (src) => src }

const trim = (origin: string) => origin.replace(/\/+$/, '')

/**
 * For a member. `images` gives each of the brief's uploads its address outside the app; read
 * each time, so an image uploaded since the page loaded is there too. An upload it does not
 * know, such as one pasted from another brief, keeps the in-app address.
 */
export function memberAddresses(origin: string, images: () => Record<string, string>): ImageAddresses {
  return {
    shown: (src) => src,
    outside: (src) => {
      const id = uploadIdOf(src)
      return id ? trim(origin) + (images()[id] ?? src) : src
    },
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
  }
}

/** Said wherever a brief is deleted: an image's addresses end with its brief. */
export const DELETE_IMAGES = 'Its images will stop loading everywhere they were pasted, including published pages that still link to them.'

/** Every uploaded image in a piece of HTML, at its address outside the app. */
export const outsideImages = (html: string, outside: ImageAddresses['outside']) =>
  html.replace(/(<img\b[^>]*?\ssrc=")(\/api\/uploads\/[^"]+)"/g, (_, lead: string, src: string) => `${lead}${outside(src)}"`)
