// Server entry point: JSON on stdin, JSON on stdout. The backend and the brief
// builder call this so that nothing outside this package ever counts or scores.
//
//   { "op": "score", "brief": Brief, "doc": TiptapDoc }      -> Result
//   { "op": "score", "brief": Brief, "blocks": Block[] }     -> Result
//   { "op": "count", "terms": [{variants}], "docs": Block[][] } -> { counts: number[][], words: number[] }
//   { "op": "version" }                                      -> { scorer, schema }
import { compile, countTokens, tokenizeBlocks } from './match.ts'
import { SCORER_VERSION, score } from './score.ts'
import { blocksFromDoc } from './tiptap.ts'
import { BREAK } from './tokenize.ts'
import { SCHEMA_VERSION, type Block, type Brief } from './types.ts'

type Request =
  | { op: 'version' }
  | { op: 'score'; brief: Brief; doc?: unknown; blocks?: Block[] }
  | { op: 'count'; terms: { variants: string[] }[]; docs: Block[][] }

function handle(req: Request): unknown {
  switch (req.op) {
    case 'version':
      return { scorer: SCORER_VERSION, schema: SCHEMA_VERSION }
    case 'score':
      return score(req.brief, req.blocks ?? blocksFromDoc((req.doc ?? {}) as never))
    case 'count': {
      const m = compile(req.terms)
      const counts: number[][] = []
      const words: number[] = []
      for (const blocks of req.docs) {
        const tokens = tokenizeBlocks(blocks)
        counts.push(countTokens(m, tokens))
        words.push(tokens.reduce((s, t) => s + (t === BREAK ? 0 : 1), 0))
      }
      return { counts, words }
    }
    default:
      throw new Error(`Unknown op: ${(req as { op: string }).op}`)
  }
}

const chunks: Buffer[] = []
process.stdin.on('data', (c: Buffer) => chunks.push(c))
process.stdin.on('end', () => {
  try {
    process.stdout.write(JSON.stringify(handle(JSON.parse(Buffer.concat(chunks).toString('utf8')) as Request)))
  } catch (e) {
    process.stderr.write(String(e instanceof Error ? e.message : e))
    process.exitCode = 1
  }
})
