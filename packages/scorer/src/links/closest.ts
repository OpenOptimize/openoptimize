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

/** Each word of a text that counts, once, in every form. "Box" and "boxes" are one word. */
function wordsIn(text: string, counted: (tokens: string[]) => string[]): string[][] {
  const found: string[][] = []
  const known = new Map<string, string[]>()
  for (const word of wordsOf(text)) {
    const [token] = counted(tokenize(word))
    if (!token) continue
    const forms = formsOf(word, token)
    let same = forms.map((form) => known.get(form)).find(Boolean)
    if (!same) found.push((same = []))
    for (const form of forms) {
      if (known.has(form)) continue
      known.set(form, same)
      same.push(form)
    }
  }
  return found
}

/** What to look pages up by: each of these words that counts, in every form a title could have it, joined by "|". */
export const wordsToFind = (words: string): string[] => wordsIn(words, counting(words))
  .filter(([token]) => token!.length > 1).slice(0, MOST_WORDS).map((forms) => forms.join('|'))

/** For a title: how many of these words it has, in any form, and how many words it has besides. */
function sharing(words: string): (title: string) => { shared: number; spare: number } {
  const counted = counting(words)
  const wanted = wordsIn(words, counted)
  return (title) => {
    const has = wordsIn(title, counted)
    const forms = new Set(has.flat())
    const shared = wanted.filter((word) => word.some((form) => forms.has(form))).length
    return { shared, spare: shared ? has.length - shared : 0 }
  }
}

/** Whether a page's title has any of the words that count. */
export const sharesWords = (words: string, title: string): boolean => sharing(words)(title).shared > 0

/**
 * These pages, those whose titles have most of the words first. Of two with as many, the title with
 * fewer other words comes first, and then the order they came in.
 */
export function closestPages<P extends { title: string }>(words: string, pages: readonly P[]): P[] {
  const share = sharing(words)
  return pages
    .map((page, at) => ({ page, at, ...share(page.title) }))
    .sort((a, b) => b.shared - a.shared || a.spare - b.spare || a.at - b.at)
    .map((p) => p.page)
}
