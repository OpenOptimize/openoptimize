# @openoptimize/scorer

The OpenOptimize score. One deterministic implementation with no runtime
dependencies. Pass a brief built from the top-ranking pages and a draft; get a
score out of 100 with every term, check and action explained.

## Install

```bash
npm install @openoptimize/scorer
```

Requires Node 22.18 or newer.

## Use

```ts
import { score, blocksFromDoc } from '@openoptimize/scorer'

const result = score(brief, blocksFromDoc(editor.getJSON()))
result.score // 0 to 100
```

AI search readiness is a separate result, never part of the score:

```ts
import { listsInDoc, readiness, tablesInDoc } from '@openoptimize/scorer'

const doc = editor.getJSON()
const ready = readiness(brief, blocksFromDoc(doc), { title, description }, tablesInDoc(doc), listsInDoc(doc))
ready.score // 0 to 100, the points of the checks that pass
ready.checks // each with what it found, the fix and its points
```

The brief JSON shape matches what the OpenOptimize brief builder produces. For
a Tiptap document, turn it into blocks with `blocksFromDoc` before scoring.

The method is written down in the
[OpenOptimize methodology](https://github.com/OpenOptimize/openoptimize/tree/main/docs/methodology).

### Command line

The package also ships a small CLI for servers (`openoptimize-scorer`): JSON on
stdin, JSON on stdout. Operations include `score`, `readiness`, `count`, `shape`,
`chars`, `keys` and `version`.

## Development in this repository

Inside the monorepo nothing needs a build. The frontend and the Google Docs
add-on import the source through an alias in their `vite.config.ts` and
`tsconfig.json`, and the backend runs `src/cli.ts` with Node directly. Only the
npm package is built, into `dist/`, by `npm run build` here
(`docs/decisions/0036-scorer-npm-package.md`).

Rules for changes to the score itself:

- Only `+ - * /` and comparisons in anything that feeds the score, so every
  JavaScript engine returns identical results. No `Math.log`, no locale-aware
  string functions, no dates, no randomness.
- Bump `SCORER_VERSION` and `package.json` `version` together when a draft could
  score differently than before.