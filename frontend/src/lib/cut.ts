import { chars } from '@openoptimize/scorer'

/**
 * `text` as a search result shows it when it runs past `max` characters: whole words, then " ...".
 * Counted as the length beside the field is, so the two always agree on what is too long.
 */
export function cutTo(text: string, max: number): string {
  const tidy = text.normalize('NFC').trim().replace(/\s+/g, ' ')
  if (chars(tidy) <= max) return tidy
  const letters = [...tidy]
  const kept = letters.slice(0, max).join('')
  const space = kept.lastIndexOf(' ')
  // One long word, or a language written without spaces, is cut where it stands.
  const whole = letters[max] === ' ' || space < kept.length / 2 ? kept : kept.slice(0, space)
  return `${whole.trimEnd()} ...`
}
