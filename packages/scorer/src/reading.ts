// How the draft reads: sentence length, measured the same way on the draft and
// on the ranking pages. A guide only. Nothing here feeds the content score.
// What counts as a sentence and as a long one: docs/decisions/0045.
import { BREAK, tokenize } from './tokenize.ts'
import type { Block, Reading } from './types.ts'

/** A sentence of more than this many words is long. */
export const LONG_SENTENCE = 25

/** The blocks read for sentences: running prose. Headings, list items, table cells and code are often not sentences at all. */
const PROSE = new Set<Block['type']>(['p', 'quote'])

const ENDS = '.!?…。！？'
const CLOSERS = '"\'”’)]»'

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
    if (ch === '\n' || ch === '\r') {
      out.push(chars.slice(start, i).join(''))
      start = ++i
      continue
    }
    if (!ENDS.includes(ch)) {
      i++
      continue
    }
    let j = i
    while (j < chars.length && ENDS.includes(chars[j]!)) j++
    while (j < chars.length && CLOSERS.includes(chars[j]!)) j++
    // CJK full stops need no space after them.
    const wide = '。！？'.includes(chars[j - 1]!) || '。！？'.includes(ch)
    let k = j
    while (k < chars.length && (chars[k] === ' ' || chars[k] === '\t' || chars[k] === '\u00a0')) k++
    const spaced = k > j
    const atEnd = k >= chars.length
    if (atEnd || ((spaced || wide) && !isLower(chars[k]!))) {
      out.push(chars.slice(start, j).join(''))
      start = k
      i = k
    } else {
      i = j
    }
  }
  if (start < chars.length) out.push(chars.slice(start).join(''))
  return out
}

/** Words in a piece of text, counted as the word count counts them. */
const wordsIn = (text: string) => tokenize(text).reduce((n, t) => n + (t === BREAK ? 0 : 1), 0)

/**
 * Sentences in the prose of a document: how many, their words, how many are
 * long, and from those the average length and the share that are long. The
 * brief builder measures every ranking page with this, so the draft and the
 * pages are always measured alike.
 */
export function reading(blocks: Block[]): Reading {
  let sentences = 0
  let words = 0
  let long = 0
  for (const b of blocks) {
    if (!PROSE.has(b.type)) continue
    for (const s of sentencesOf(b.text)) {
      const n = wordsIn(s)
      if (n === 0) continue
      sentences++
      words += n
      if (n > LONG_SENTENCE) long++
    }
  }
  return {
    sentences,
    words,
    long,
    average: sentences ? words / sentences : 0,
    longShare: sentences ? long / sentences : 0,
  }
}
