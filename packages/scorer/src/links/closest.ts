// Pages for words a writer selected, to link by hand. It puts pages in order and turns none away.
import { tokenize } from '../tokenize.ts'
import { mainWords, wordsOf } from './phrases.ts'

/**
 * The parts of these words to look pages up by: each of its main words, cut where its singular and
 * plural part ways, so "batteries" also finds "battery". One with an accent is given both ways.
 */
export function wordsToFind(words: string): string[] {
  const parts = wordsOf(words).flatMap((word) => {
    const [token] = mainWords(tokenize(word))
    if (!token || token.length < 2) return []
    const part = token.length > 3 ? token.replace(/y$/, '') : token
    const written = word.toLowerCase()
    return written.includes(part) ? [part] : [part, written]
  })
  return [...new Set(parts)]
}

/** Whether a page's title has any of the main words. */
export function sharesWords(words: string, title: string): boolean {
  const has = new Set(mainWords(tokenize(title)))
  return mainWords(tokenize(words)).some((w) => has.has(w))
}

/**
 * These pages, those whose titles have most of the words first. Of two with as many, the title with
 * fewer other words comes first, and then the order they came in.
 */
export function closestPages<P extends { title: string }>(words: string, pages: readonly P[]): P[] {
  const wanted = new Set(mainWords(tokenize(words)))
  if (!wanted.size) return [...pages]
  return pages
    .map((page, at) => {
      const has = new Set(mainWords(tokenize(page.title)))
      const shared = [...has].filter((w) => wanted.has(w)).length
      return { page, at, shared, spare: shared ? has.size - shared : 0 }
    })
    .sort((a, b) => b.shared - a.shared || a.spare - b.spare || a.at - b.at)
    .map((p) => p.page)
}
