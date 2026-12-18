// Where an uploaded image is seen (decision 0041). The draft keeps `/api/uploads/<id>`,
// which loads only with a session in the image's workspace. A share link sees the image
// through the link, until the link is revoked. A copy or an export carries an address
// that works without a session: a member's lasts until the brief is deleted, a link's
// until the link is revoked.

const STORED = /^\/api\/uploads\/([^/?#"\s]+)$/

/** The upload an address in the draft points to, or null for any other image. */
export const uploadIdOf = (src: string): string | null => STORED.exec(src)?.[1] ?? null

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

/** For a share link: every upload is seen through the link, in the page and outside it. */
export function linkAddresses(origin: string, token: string): ImageAddresses {
  const through = (src: string) => {
    const id = uploadIdOf(src)
    return id ? `/api/shared/${encodeURIComponent(token)}/uploads/${id}` : src
  }
  return { shown: through, outside: (src) => (uploadIdOf(src) ? trim(origin) + through(src) : src) }
}

/** Said wherever a brief is deleted: an image's addresses end with its brief. */
export const DELETE_IMAGES = 'Its images will stop loading everywhere they were pasted, including published pages that still link to them.'

/** Every uploaded image in a piece of HTML, at its address outside the app. */
export const outsideImages = (html: string, outside: ImageAddresses['outside']) =>
  html.replace(/(<img\b[^>]*?\ssrc=")(\/api\/uploads\/[^"]+)"/g, (_, lead: string, src: string) => `${lead}${outside(src)}"`)
