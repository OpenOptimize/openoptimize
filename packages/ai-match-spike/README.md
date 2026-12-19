# AI match spike (throwaway)

Spike for [#203](https://github.com/OpenOptimize/openoptimize/issues/203). Not shipped, no
tests, not part of `npm run check`. The write-up is in
[`docs/methodology/ai-match-spike.md`](../../docs/methodology/ai-match-spike.md).

```bash
npm run spike -w @openoptimize/ai-match-spike
```

It loads the two models in full precision, prints the cost and accuracy tables
and lists every wrong call. The first run downloads the two public model files
(about 0.5 GB) into `.cache/models/`. No search or AI service is called.

- `RUNS=5` repeats per timing measurement.
- `BATCH=8` is the NLI batch size.
- `TIMING_ONLY=1` skips the accuracy pass.
- `JSON_OUT=path` also writes the numbers as JSON.

`fixtures/` is the labelled test set: one file per keyword, ten facts each, and
two drafts (`page`, `planted`) with a label for every fact.
