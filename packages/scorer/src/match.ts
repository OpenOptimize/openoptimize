import { BREAK, tokenize, tokenizeSpans } from './tokenize.ts'
import type { Block, Term } from './types.ts'

type Pattern = { term: number; tokens: string[] }

/** Compiled term variants, indexed by first token. Build once per brief. */
export type Matcher = { terms: number; byFirst: Map<string, Pattern[]> }

export function compile(terms: Pick<Term, 'variants'>[]): Matcher {
  const byFirst = new Map<string, Pattern[]>()
  terms.forEach((t, term) => {
    const seen = new Set<string>()
    for (const v of t.variants) {
      const tokens = tokenize(v).filter((x) => x !== BREAK)
      const key = tokens.join(' ')
      if (!tokens.length || seen.has(key)) continue
      seen.add(key)
      const first = tokens[0]!
      const list = byFirst.get(first)
      if (list) list.push({ term, tokens })
      else byFirst.set(first, [{ term, tokens }])
    }
  })
  // Longest first, so one term's longer variant wins over its own shorter one.
  for (const list of byFirst.values()) list.sort((a, b) => b.tokens.length - a.tokens.length)
  return { terms: terms.length, byFirst }
}

/**
 * Count each term in a token stream. Different terms may overlap ("sourdough"
 * and "sourdough starter" both count in "sourdough starter"). Variants of the
 * same term never double count: the longest match at a position wins and
 * shorter variants of that term are skipped until it ends.
 */
export function countTokens(m: Matcher, tokens: string[], counts: number[] = new Array<number>(m.terms).fill(0)): number[] {
  eachMatch(m, tokens, (term) => counts[term]!++)
  return counts
}

/** The one place a term is matched. Counting and showing a match in place both come through here, so they cannot disagree. */
function eachMatch(m: Matcher, tokens: string[], found: (term: number, at: number, length: number) => void): void {
  const busyUntil = new Array<number>(m.terms).fill(0)
  for (let i = 0; i < tokens.length; i++) {
    const list = m.byFirst.get(tokens[i]!)
    if (!list) continue
    for (const p of list) {
      if (i < busyUntil[p.term]!) continue
      const n = p.tokens.length
      if (i + n > tokens.length) continue
      let hit = true
      for (let k = 1; k < n; k++) {
        if (tokens[i + k] !== p.tokens[k]) {
          hit = false
          break
        }
      }
      if (hit) {
        found(p.term, i, n)
        busyUntil[p.term] = i + n
      }
    }
  }
}

/** One use of a term: which block it is in, and where in that block's text. */
export type Use = { term: number; block: number; from: number; to: number }

/** Every use of every term, in reading order. Counts taken from this list equal `countTokens` over the same blocks. */
export function findUses(m: Matcher, blocks: Block[]): Use[] {
  const tokens: string[] = []
  const block: number[] = []
  const from: number[] = []
  const to: number[] = []
  blocks.forEach((b, index) => {
    const spans = tokenizeSpans(b.text)
    if (!spans.tokens.length) return
    if (tokens.length && tokens[tokens.length - 1] !== BREAK) {
      tokens.push(BREAK)
      block.push(-1)
      from.push(-1)
      to.push(-1)
    }
    spans.tokens.forEach((t, k) => {
      tokens.push(t)
      block.push(index)
      from.push(spans.at ? spans.at[2 * k]! : -1)
      to.push(spans.at ? spans.at[2 * k + 1]! : -1)
    })
  })
  const out: Use[] = []
  eachMatch(m, tokens, (term, at, length) => {
    if (from[at]! < 0) return
    out.push({ term, block: block[at]!, from: from[at]!, to: to[at + length - 1]! })
  })
  return out
}

/** Tokens of a document, with a break between blocks. */
export function tokenizeBlocks(blocks: Block[]): string[] {
  const out: string[] = []
  for (const b of blocks) {
    const t = tokenize(b.text)
    if (!t.length) continue
    if (out.length && out[out.length - 1] !== BREAK) out.push(BREAK)
    for (const x of t) out.push(x)
  }
  return out
}

/** True when every keyword token appears somewhere in the text. */
export function hasAllTokens(text: string, keywordTokens: string[]): boolean {
  if (!keywordTokens.length) return false
  const have = new Set(tokenize(text))
  return keywordTokens.every((k) => tokenize(k).every((t) => t === BREAK || have.has(t)))
}
