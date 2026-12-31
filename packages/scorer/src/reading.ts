// How the draft reads: sentence length, measured the same way on the draft and
// on the ranking pages. A guide only. Nothing here feeds the content score.
// What counts as a sentence and as a long one: docs/decisions/0048.
import { BREAK, tokenize } from './tokenize.ts'
import type { Block, Reading } from './types.ts'

/** A sentence of more than this many words is long. */
export const LONG_SENTENCE = 25

/**
 * The blocks read for sentences: paragraphs, the running prose. Headings, list
 * items, table cells and code are often not sentences at all. Quotes are left
 * out too: the editor keeps each paragraph of a quote apart, but a ranking
 * page's quote is read as one block, so the two could not be measured alike.
 */
const PROSE = new Set<Block['type']>(['p'])

const ENDS = '.!?…。！？'
const WIDE = '。！？'
/** “ and ‘ close a German quote („So.“), so they are taken as closing when they follow a stop. */
const CLOSERS = '"\'”’“‘)]»›«‹」』'
/** French sets a space before its closing guillemet: « Tu viens ? » */
const SPACED_CLOSERS = '»›'
/** What may come before the next word's first letter: quotes, opening brackets, dashes, ¿ ¡ and space within a line. */
const LEADING = /^[\p{Ps}\p{Pi}\p{Pf}\p{Pd}"'¿¡]$|^[^\S\n\r\u2028\u2029]$/u
/** Space within a line: the kinds a browser and the page extractor may each leave, no-break ones included. */
const SPACE = /^[^\S\n\r\u2028\u2029]$/u
/**
 * Sentence marks and double quotes are not words, though the tokenizer keeps a
 * full-width stop, an ellipsis or a curly quote as one. Apostrophes stay: they
 * join a word ("isn’t").
 */
const MARKS = /[.!?…。！？"“”«»‹›„「」『』]/g

/** A letter a sentence would not start with: "e.g. the" is one sentence, "3.5" is never split. */
const isLower = (ch: string) => ch !== ch.toUpperCase() && ch === ch.toLowerCase()

/**
 * Split one block's text into sentences. A sentence ends at a line break, or
 * at a run of . ! ? … (closing quotes and brackets kept with it) followed by
 * space, unless the next word starts with a lower-case letter. The end of the
 * block ends the last one.
 */
export function sentencesOf(text: string): string[] {
  const out: string[] = []
  const chars = [...text]
  let start = 0
  let i = 0
  while (i < chars.length) {
    const ch = chars[i]!
    if (ch === '\n' || ch === '\r' || ch === '\u2028' || ch === '\u2029') {
      out.push(chars.slice(start, i).join(''))
      // \r\n is one break, not two.
      if (ch === '\r' && chars[i + 1] === '\n') i++
      start = ++i
      continue
    }
    if (!ENDS.includes(ch)) {
      i++
      continue
    }
    // A spaced ellipsis (". . .", with any kind and number of spaces) is read as one mark: a dot followed by spaces and a dot does not end anything yet.
    if (ch === '.') {
      let gap = i + 1
      while (gap < chars.length && SPACE.test(chars[gap]!)) gap++
      // Only single dots: "over.  ...Was" is a stop and then an opening ellipsis.
      // Nor a word that starts with a dot: "C#. .NET is" is two sentences.
      const next = chars[gap + 1]
      if (gap > i + 1 && chars[gap] === '.' && next !== '.' && !(next !== undefined && /[\p{L}\p{N}]/u.test(next))) {
        i = gap
        continue
      }
    }
    let j = i
    let wide = false
    while (j < chars.length && ENDS.includes(chars[j]!)) {
      if (WIDE.includes(chars[j]!)) wide = true
      j++
    }
    for (;;) {
      if (j < chars.length && CLOSERS.includes(chars[j]!)) j++
      else {
        let t = j
        while (t < chars.length && SPACE.test(chars[t]!)) t++
        // A spaced » closes only when a space, the end, a closer or , ; : or a stop follows it; a German » opens a quote: ». »Komm«, ». »‚Nein‘«.
        const after = chars[t + 1]
        const closes = after === undefined || SPACE.test(after) || CLOSERS.includes(after) || ',;:'.includes(after) || ENDS.includes(after)
        if (t > j && t < chars.length && SPACED_CLOSERS.includes(chars[t]!) && closes) j = t + 1
        else break
      }
    }
    let k = j
    while (k < chars.length && SPACE.test(chars[k]!)) k++
    const spaced = k > j
    let first = k
    while (first < chars.length && LEADING.test(chars[first]!)) first++
    const atEnd = k >= chars.length
    // French spaces ? and ! from what they end ("pensez . . . ?"): the sentence ends at that mark, not this one.
    const moreMarks = !atEnd && '?!'.includes(chars[k]!)
    // A full-width stop ends a sentence whatever follows; the others need a space and no lower-case word after.
    if (atEnd || wide || (spaced && !moreMarks && !(first < chars.length && isLower(chars[first]!)))) {
      out.push(chars.slice(start, j).join(''))
      start = k
      i = k
    } else {
      i = j
    }
  }
  if (start < chars.length) out.push(chars.slice(start).join(''))
  // Blank lines leave empty pieces; they are not sentences.
  return out.filter((piece) => piece.trim() !== '')
}

/** The words of a sentence, as the word count counts them, with its sentence marks left out. */
const wordsOf = (text: string) => tokenize(text.replace(MARKS, ' ')).filter((t) => t !== BREAK)

/**
 * Syllables in an English word, by its groups of vowels. Close, not exact: a rule cannot know every word.
 * The draft and the pages are counted the same way, so a miss falls on both. A number or a code counts as one.
 */
export function syllables(word: string): number {
  const w = word.toLowerCase().normalize('NFD').replace(/[^a-z]/g, '')
  if (/\d/.test(word) || w.length <= 3) return 1
  // An "e" inside a joined word is as silent as at its end: "some-thing", "wire-less", "move-ment".
  const joined = w.replace(/^every/, 'evry').replace(/some(?=.)/, 'som').replace(/(?<=..[^aeiouyl])e(?=(?:ment|less|ful|ly)s?$)/, '')
  const spoken = joined.replace(/(?:[^laeiouy]es|[^aeiouydt]ed|[^laeiouy]e)$/, (end) => end[0]!).replace(/^y/, '')
  // "-ses", "-ches" and "-ges" are spoken; so are both vowels in "radio" and "idea", but not in "-tion".
  const extra = (/(?:[sxz]|ch|sh|c|g)es$/.test(w) ? 1 : 0) + (w.match(/(?:[^tcsg]i[ao]|[aeiouy]ing$|creat|iet|deo|[dr]eas?$)/g)?.length ?? 0)
  return Math.max(1, (spoken.match(/[aeiouy]+/g)?.length ?? 0) + extra)
}

/** The Flesch-Kincaid grade: the US school year that reads this with ease. Never under 0. */
const gradeOf = (sentences: number, words: number, syllablesIn: number) => (words ? Math.max(0, (0.39 * words) / sentences + (11.8 * syllablesIn) / words - 15.59) : 0)

/**
 * Sentences in the paragraphs of a document: how many, their words, how many are
 * long, and from those the average length and the share that are long. The
 * brief builder measures every ranking page with this, so the draft and the
 * pages are always measured alike.
 */
export function reading(blocks: Block[]): Reading {
  let sentences = 0
  let words = 0
  let long = 0
  let spoken = 0
  for (const b of blocks) {
    // A block always has text; a server caller could still send none, or no block.
    if (!b || !PROSE.has(b.type) || typeof b.text !== 'string') continue
    for (const s of sentencesOf(b.text)) {
      const list = wordsOf(s)
      const n = list.length
      if (n === 0) continue
      sentences++
      words += n
      for (const w of list) spoken += syllables(w)
      if (n > LONG_SENTENCE) long++
    }
  }
  return {
    sentences,
    words,
    long,
    average: sentences ? words / sentences : 0,
    longShare: sentences ? long / sentences : 0,
    grade: gradeOf(sentences, words, spoken),
  }
}
