// The page address a draft keeps (decision 0054): lower case letters, digits and marks in any
// script, with single hyphens between the parts, at most SLUG_MAX characters. The server checks
// the same rules on save; this brings what is typed inside them.
export const SLUG_MAX = 200

const OUTSIDE = /[^\p{L}\p{M}\p{Nd}-]+/gu

const tidy = (value: string) =>
  value
    .normalize('NFC')
    .toLowerCase()
    .replace(OUTSIDE, '-')
    .replace(/-{2,}/g, '-')
    .replace(/^-+/, '')

/**
 * What is typed, made into a slug by the rules above: no hyphen at either end, each part starting with
 * a letter or digit, cut by whole characters at SLUG_MAX. It is applied once, when the field loses
 * focus and on save, never while typing, so the cursor and an input method are left alone.
 */
export function savedSlug(value: string): string {
  // By code point, so a character outside the basic plane is never cut in half.
  return Array.from(tidy(value))
    .slice(0, SLUG_MAX)
    .join('')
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

/** Something is in the box, but none of it can be part of a slug. Only an empty box clears the slug. */
export function unusable(value: string): boolean {
  return value !== '' && savedSlug(value) === ''
}
