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

The tips shown under the AI search score are a separate result with no number:

```ts
import { readinessFromDoc } from '@openoptimize/scorer'

const ready = readinessFromDoc(brief, editor.getJSON(), { title, description })
ready.checks // each with whether it passes, what it found and the fix
```

The AI search score is a second number, separate from the first. The scorer
calls no model: `requestsFor` gives the questions to send one, `readReply` reads
what comes back, and `aiScore` works out the score from the saved labels.

```ts
import { aiScore } from '@openoptimize/scorer'

const ai = aiScore({ keyword, facts, answers, ticks }, blocks)
ai.score // 0 to 100, or null with the reason in ai.why
```

Internal link suggestions are separate again: which of a site's own pages a draft could link to, and from which words.

```ts
import { linkTargets, suggestLinksFromDoc } from '@openoptimize/scorer'

const { targets } = linkTargets(brief, pages) // pages with the profiles the site index stores
suggestLinksFromDoc(targets, editor.getJSON()).suggestions // each with `places`. A weaker `close` one has them in `closest`, by term
```

Keep the `targets` list and pass the same one each time: its phrases are prepared once.

The brief JSON shape matches what the OpenOptimize brief builder produces. For
a Tiptap document, turn it into blocks with `blocksFromDoc` before scoring.

The method is written down in the
[OpenOptimize methodology](https://github.com/OpenOptimize/openoptimize/tree/main/docs/methodology).

### Command line

The package also ships a small CLI for servers (`openoptimize-scorer`): JSON on
stdin, JSON on stdout. Operations include `score`, `readiness`, `ai_score`, `link_targets`, `suggest_links`, `count`, `shape`,
`reading`, `chars`, `keys` and `version`.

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