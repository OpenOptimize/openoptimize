# @openoptimize/scorer

The OpenOptimize score. One deterministic implementation with no runtime
dependencies. The editor runs it in a Web Worker while you type; the backend
runs the same code under Node when a draft is saved; the brief builder calls
it to count terms in competitor pages, so target ranges and draft counts can
never disagree about what counts as a use.

```ts
import { score, blocksFromDoc } from '@openoptimize/scorer'

const result = score(brief, blocksFromDoc(editor.getJSON()))
result.score // 0 to 100
```

The method is documented in [`docs/methodology`](../../docs/methodology).
`src/cli.ts` is the server entry point (JSON on stdin, JSON on stdout). Node 22.18 or
newer runs it directly, so there is no build step: `node src/cli.ts`.

Rules for changes:

- Only `+ - * /` and comparisons in anything that feeds the score, so every
  JavaScript engine returns identical results. No `Math.log`, no locale-aware
  string functions, no dates, no randomness.
- Bump `SCORER_VERSION` when a draft could score differently than before.
