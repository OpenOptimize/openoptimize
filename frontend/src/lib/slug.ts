// The page address a draft keeps (decision 0054): lower case letters, digits and marks in any
// script, with single hyphens between the parts, at most SLUG_MAX characters. The server checks
// the same rules on save; this keeps what is typed inside them.
export const SLUG_MAX = 200

const OUTSIDE = /[^\p{L}\p{M}\p{Nd}-]+/gu

/** A slug as it is typed: lower case, spaces and other characters turned into hyphens, doubled hyphens joined. A trailing hyphen stays, as the next word is coming. */
export function typedSlug(value: string): string {
  const clean = value
    .normalize('NFC')
    .toLowerCase()
    .replace(OUTSIDE, '-')
    .replace(/-{2,}/g, '-')
    .replace(/^-+/, '')
  // By code point, so a character outside the basic plane is never cut in half.
  return Array.from(clean).slice(0, SLUG_MAX).join('')
}

/** A slug as it is saved: no hyphen at either end, and each part starting with a letter or digit. */
export function savedSlug(value: string): string {
  return typedSlug(value)
    .split('-')
    .map((part) => part.replace(/^\p{M}+/u, ''))
    .filter(Boolean)
    .join('-')
}

/** The slug a keyword makes, cut at a part boundary when it is over the limit. */
export function slugOf(keyword: string): string {
  const slug = savedSlug(keyword)
  const points = Array.from(slug)
  if (points.length <= SLUG_MAX) return slug
  const cut = points.slice(0, SLUG_MAX).join('')
  return cut.slice(0, Math.max(cut.lastIndexOf('-'), 0)) || cut
}
