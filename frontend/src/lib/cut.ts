import { chars } from '@openoptimize/scorer'

/** What the eye reads as one character, such as a flag or a letter with its marks. Older browsers lack the splitter. */
const characters = (text: string): string[] =>
  'Segmenter' in Intl ? Array.from(new Intl.Segmenter().segment(text), (s) => s.segment) : [...text]

/**
 * `text` as a search result shows it when it runs past `max` characters: whole words, then " ...".
 * Counted as the length beside the field is, so the two always agree on what is too long.
 */
export function cutTo(text: string, max: number): string {
  const tidy = text.normalize('NFC').trim().replace(/\s+/g, ' ')
  if (chars(tidy) <= max) return tidy
  let kept = ''
  let room = max
  for (const one of characters(tidy)) {
    room -= [...one].length
    if (room < 0) break
    kept += one
  }
  const space = kept.lastIndexOf(' ')
  // One long word, or a language written without spaces, is cut where it stands.
  const whole = tidy[kept.length] === ' ' || space < kept.length / 2 ? kept : kept.slice(0, space)
  // A comma or a divider left at the end reads as a mistake before the dots.
  return `${whole.replace(/[\s,.;:|–—-]+$/u, '')} ...`
}
