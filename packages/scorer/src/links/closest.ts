// Pages for words a writer selected, to link by hand. It puts pages in order and turns none away.
import { tokenize } from '../tokenize.ts'
import { contentWords, mainWords, wordsOf } from './phrases.ts'

/** Which of a text's words count: the main ones or, where these words have none, all but function words. */
const counting = (words: string) => (mainWords(tokenize(words)).length ? mainWords : contentWords)

/**
 * The parts of these words to look pages up by: each that counts, cut where its singular and plural
 * part ways, so "batteries" also finds "battery". One with an accent is given both ways.
 */
export function wordsToFind(words: string): string[] {
  const counted = counting(words)
  const parts = wordsOf(words).flatMap((word) => {
    const [token] = counted(tokenize(word))
    if (!token || token.length < 2) return []
    const written = word.toLowerCase()
    const part = token.length > 3 ? token.replace(written.endsWith('es') ? /[ye]$/ : /y$/, '') : token
    return written.includes(part) ? [part] : [part, written]
  })
  return [...new Set(parts)]
}

/** Whether a page's title has any of the words that count. */
export function sharesWords(words: string, title: string): boolean {
  const counted = counting(words)
  const has = new Set(counted(tokenize(title)))
  return counted(tokenize(words)).some((w) => has.has(w))
}

/**
 * These pages, those whose titles have most of the words first. Of two with as many, the title with
 * fewer other words comes first, and then the order they came in.
 */
export function closestPages<P extends { title: string }>(words: string, pages: readonly P[]): P[] {
  const counted = counting(words)
  const wanted = new Set(counted(tokenize(words)))
  if (!wanted.size) return [...pages]
  return pages
    .map((page, at) => {
      const has = new Set(counted(tokenize(page.title)))
      const shared = [...has].filter((w) => wanted.has(w)).length
      return { page, at, shared, spare: shared ? has.size - shared : 0 }
    })
    .sort((a, b) => b.shared - a.shared || a.spare - b.spare || a.at - b.at)
    .map((p) => p.page)
}
