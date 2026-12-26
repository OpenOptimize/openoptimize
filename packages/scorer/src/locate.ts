import { findUses } from './match.ts'
import { matcherFor } from './score.ts'
import { sourcedBlocksFromDoc, type PMNode, type SourcedBlock } from './tiptap.ts'
import type { Brief } from './types.ts'

/** Part of a use that sits in one text node: the node's path from the document root, and the characters within it. */
export type Piece = { path: number[]; from: number; to: number }
/** One use of a brief term in an editor document. `term` is its index in `brief.terms`. */
export type TermUse = { term: number; pieces: Piece[] }

/**
 * Where every brief term is used in an editor document, in reading order.
 * It reads the document and matches exactly as `score` does, so the number of
 * uses found for a term is the count the score reports. A use is in more
 * than one piece when formatting splits it across text nodes.
 */
export function locate(brief: Brief, doc: PMNode): TermUse[] {
  const blocks = sourcedBlocksFromDoc(doc)
  const out: TermUse[] = []
  for (const use of findUses(matcherFor(brief), blocks)) {
    const pieces = piecesOf(blocks[use.block]!, use)
    if (pieces.length) out.push({ term: use.term, pieces })
  }
  return out
}

/** A stretch of a block's text as the text nodes it sits in. */
export function piecesOf(block: SourcedBlock, place: { from: number; to: number }): Piece[] {
  const pieces: Piece[] = []
  for (const run of block.runs) {
    const from = Math.max(place.from, run.at)
    const to = Math.min(place.to, run.at + run.length)
    if (from < to) pieces.push({ path: run.path, from: from - run.at, to: to - run.at })
  }
  return pieces
}
