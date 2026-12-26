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

// Normalising sorts each run of accents, in time that grows with the square of the run, and a
// draft can hold a run of any length. A joiner (U+034F) after every 30, as Unicode's Stream-Safe
// Text Format sets out, keeps every run short. MARKS takes the joiners out again.
const LONG_RUN = /[\p{M}\uFF9E\uFF9F]{30}/gu

/** The text with a joiner in every long run of accents, so that normalising it stays quick. */
export const shortRuns = (text: string): string => text.replace(LONG_RUN, '$&\u034F')

const fold = (text: string): string => shortRuns(text).normalize('NFKD').replace(MARKS, '').replace(APOSTROPHES, '').toLowerCase()

/** Split folded text into tokens. With `at`, also note where each token starts and ends in it. */
function scan(s: string, at?: number[]): string[] {
  const out: string[] = []
  let word = ''
  let start = 0
  let i = 0
  const flush = () => {
    if (word) {
      out.push(stem(word))
      at?.push(start, i)
    }
    word = ''
  }
  for (const ch of s) {
    const c = ch.charCodeAt(0)
    const alnum = (c >= 97 && c <= 122) || (c >= 48 && c <= 57) || c > 127
    if (alnum && !BREAKERS.test(ch)) {
      if (!word) start = i
      word += ch
    } else {
      flush()
      if (BREAKERS.test(ch) && out.length > 0 && out[out.length - 1] !== BREAK) {
        out.push(BREAK)
        at?.push(i, i)
      }
    }
    i += ch.length
  }
  flush()
  return out
}

/** Lower-case, strip accents and apostrophes, split on anything not a letter or digit. */
export function tokenize(text: string): string[] {
  return scan(fold(text))
}

/** Tokens with the place each one sits in the text as written. `at` holds a start and an end for every token. */
export type Spans = { tokens: string[]; at: number[] | null }

/**
 * The same tokens as `tokenize`, plus where each sits in the original text,
 * so a match can be shown in place. Folding can change a character's length
 * (an accent comes off, an apostrophe goes), so positions are mapped back
 * through each original character. If that map cannot be trusted the tokens
 * still come back, without positions: a use may go unmarked, never miscounted.
 */
export function tokenizeSpans(text: string): Spans {
  const s = fold(text)
  const at: number[] = []
  const tokens = scan(s, at)
  if (s === text) return { tokens, at }
  // For each folded character, where its original character starts and ends.
  const from: number[] = []
  const to: number[] = []
  let o = 0
  for (const ch of text) {
    const c = ch.charCodeAt(0)
    const n = c < 128 ? (c === 39 || c === 96 ? 0 : 1) : fold(ch).length
    for (let k = 0; k < n; k++) {
      from.push(o)
      to.push(o + ch.length)
    }
    o += ch.length
  }
  if (from.length !== s.length) return { tokens, at: null }
  for (let k = 0; k < at.length; k += 2) {
    const a = at[k]!
    const b = at[k + 1]!
    if (b > a) {
      at[k] = from[a]!
      at[k + 1] = to[b - 1]!
    } else {
      at[k] = at[k + 1] = a < from.length ? from[a]! : o
    }
  }
  return { tokens, at }
}

export function countWords(text: string): number {
  let n = 0
  for (const t of tokenize(text)) if (t !== BREAK) n++
  return n
}
