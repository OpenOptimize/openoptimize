import { BREAK, tokenize } from './tokenize.ts'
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
        counts[p.term]!++
        busyUntil[p.term] = i + n
      }
    }
  }
  return counts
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
