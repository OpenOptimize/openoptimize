// Pages for words a writer selected, to link by hand. It puts pages in order and turns none away.
import { tokenize } from '../tokenize.ts'
import { mainWords } from './phrases.ts'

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
