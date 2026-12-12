// Turning text into comparable tokens. Everything that decides whether a term
// "appears" lives here and in match.ts, and nowhere else in the project.

/** Marks a place a phrase cannot span: sentence punctuation or a block edge. */
export const BREAK = ''

const BREAKERS = /[.!?;:,()[\]{}"“”—–/|\n\r\t]/
const APOSTROPHES = /['’‘`]/g
const MARKS = /[̀-ͯ]/g

/**
 * Plural folding only (Harman's S-stemmer). Deliberately weak: it never merges
 * two different words, so a term only ever matches forms a reader would call
 * the same word. Other inflections arrive as explicit variants from the brief.
 */
export function stem(word: string): string {
  const n = word.length
  if (n > 3 && word.endsWith('ies') && !/[ae]ies$/.test(word)) return word.slice(0, n - 3) + 'y'
  if (n > 3 && word.endsWith('es') && !/[aeo]es$/.test(word)) return word.slice(0, n - 1)
  if (n > 2 && word.endsWith('s') && !/[us]s$/.test(word)) return word.slice(0, n - 1)
  return word
}

/** Lower-case, strip accents and apostrophes, split on anything not a letter or digit. */
export function tokenize(text: string): string[] {
  const out: string[] = []
  const s = text.normalize('NFKD').replace(MARKS, '').replace(APOSTROPHES, '').toLowerCase()
  let word = ''
  const flush = () => {
    if (word) out.push(stem(word))
    word = ''
  }
  for (const ch of s) {
    const c = ch.charCodeAt(0)
    const alnum = (c >= 97 && c <= 122) || (c >= 48 && c <= 57) || c > 127
    if (alnum && !BREAKERS.test(ch)) word += ch
    else {
      flush()
      if (BREAKERS.test(ch) && out.length > 0 && out[out.length - 1] !== BREAK) out.push(BREAK)
    }
  }
  flush()
  return out
}

export function countWords(text: string): number {
  let n = 0
  for (const t of tokenize(text)) if (t !== BREAK) n++
  return n
}
