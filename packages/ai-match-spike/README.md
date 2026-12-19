# AI match spike (throwaway)

Spike for [#203](https://github.com/OpenOptimize/openoptimize/issues/203). Not shipped,
and not a workspace of the root package (the root `package.json` excludes it), so
it has its own `package-lock.json` and does not affect CI or the root install.
The write-up is in [`docs/methodology/ai-match-spike.md`](../../docs/methodology/ai-match-spike.md).

```bash
cd packages/ai-match-spike
npm install
npm test        # fixture shape, sentence and passage splitting, the decision rule
npm run spike   # loads the models, prints the cost and accuracy tables
```

The first `spike` run downloads the two public model files (about 0.81 GiB) into
`.cache/models/` at the repository root, which is git-ignored. No search or AI
service is called.

- `RUNS=5` repeats per timing measurement.
- `BATCH=8` is the NLI batch size.
- `TIMING_ONLY=1` skips the accuracy pass.
- `JSON_OUT=path` also writes the timing and accuracy numbers as JSON (not memory or load time; skipped with `TIMING_ONLY=1`).

`fixtures/` is the labelled test set: one file per keyword, ten facts each, and
two drafts (`page`, `planted`) with a label for every fact.
