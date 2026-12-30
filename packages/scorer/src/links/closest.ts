// Pages for words a writer selected, to link by hand. It puts pages in order and turns none away.
import { tokenize } from '../tokenize.ts'
import { contentWords, mainWords, wordsOf } from './phrases.ts'

/** Which of a text's words count: the main ones or, where these words have none, all but function words. */
const counting = (words: string) => (mainWords(tokenize(words)).length ? mainWords : contentWords)

/** As many words as are looked up. */
const MOST_WORDS = 12

/** A word as written, and its singular and plural. Some are not words ("hous"), which finds nothing it should not. */
function formsOf(word: string, token: string): string[] {
  const written = word.toLowerCase()
  const ones = [token]
  if (/(?:s|x|z|ch|sh)es$/.test(written)) ones.push(written.slice(0, -2))
  if (/ies$/.test(written)) ones.push(written.slice(0, -1))
  const many = ones.map((one) => (/[^aeiou]y$/.test(one) ? `${one.slice(0, -1)}ies` : /(?:s|x|z|ch|sh)$/.test(one) ? `${one}es` : `${one}s`))
  return [...new Set([...ones, ...many, ...(token === written ? [] : [written])])]
}

/** What to look pages up by: each of these words that counts, in every form a title could have it, joined by "|". */
export function wordsToFind(words: string): string[] {
  const counted = counting(words)
  const found = new Map<string, string>()
  for (const word of wordsOf(words)) {
    const [token] = counted(tokenize(word))
    if (token && token.length > 1 && !found.has(token)) found.set(token, formsOf(word, token).join('|'))
  }
  return [...found.values()].slice(0, MOST_WORDS)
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
