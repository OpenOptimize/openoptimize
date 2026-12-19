# Spike: running the AI fact matcher on the server

Issue [#203](https://github.com/OpenOptimize/openoptimize/issues/203). This
checks the cost and accuracy of the matcher planned for the AI search score
before the matcher package is built. The script and fixtures are in
`packages/ai-match-spike/` and are throwaway.

## What was run

1. Split the draft into sentences, then add every adjacent sentence pair as a
   passage.
2. Embed passages and facts with `Xenova/bge-small-en-v1.5` (CLS pooling,
   normalised; the facts carry the bge query prefix). Take the 3 passages
   closest to each fact.
3. Run `Xenova/nli-deberta-v3-base` on each (passage, fact) pair, premise the
   passage and hypothesis the fact.
4. Over the 3 passages: **covered** if the best entailment is 0.5 or more, else
   **contradicted** if the best contradiction is 0.5 or more, else **missing**.

Both models run in full precision (fp32) on CPU with transformers.js 4.3.2 in
Node. The number-range check is not part of this spike.

Licences: bge-small is MIT, nli-deberta-v3-base is Apache-2.0, transformers.js is
Apache-2.0. All are permissive and compatible with the MIT core.

## Hardware

Apple M1 Pro, 10 cores, 32 GB, macOS, Node 22.23. The machine was busy with
other agent sessions: the load average was 29 to 35 on 10 cores during every
run. The timings below are therefore slow and noisy. Treat them as an upper
bound on this machine, not a server number.

## Cost

| measure | value |
|---|---|
| Model load, files already on disk | 1.2 s |
| First match after load | 0.06 s |
| Memory (RSS) before load | 84 MB |
| Memory with both models loaded | 2,094 MB |
| Peak memory, whole run | 2,120 MB |
| Memory after the timing runs | 883 MB |

Memory is high for two small models because onnxruntime allocates large
working buffers for the first inference. It fell to under 900 MB once those
were released, so a server worker should be sized for about 2.1 GB at peak, not
for the 0.5 GB of model files. Cold start does not include the one-off
download, which depends on the network.

Time per draft, 30 facts, median of 5 runs, under the load described above:

| words | passages | NLI pairs | embed | NLI | total | min to max | CPU time |
|---|---|---|---|---|---|---|---|
| 1,011 | 135 | 90 | 1.5 s | 4.3 s | 5.8 s | 5.2 to 5.9 s | 24.5 s |
| 3,005 | 397 | 90 | 3.5 s | 3.4 s | 6.7 s | 6.6 to 8.7 s | 32.7 s |

The NLI stage is a fixed 90 pairs (30 facts × 3 passages), so draft length
only moves the embedding stage. A 3× longer draft cost about 15% more in total.
Batching NLI pairs by length (batch of 8) was faster than one at a time (batch
of 1: about 9 s for 1,000 words). The CPU time is higher than the wall time
because onnxruntime spreads work across cores. Do not read it as the time on a
quiet machine: re-measure on the real server size before setting a budget.

The drafts for timing are built from fixture text (repeated sentences), so
they test cost, not accuracy.

## Accuracy

Test set: 10 keywords, 10 facts each, 2 drafts each, 200 labelled fact ×
draft cases. Per keyword, the `page` draft is a page-style write-up that covers
about 6 or 7 of the 10 facts and leaves the rest out. The `planted` draft is
the same text with three or four sentences changed to contradict a fact and one
changed to cover a fact the first left out.

**174 of 200 right (87.0%).** Page drafts 91/100, planted drafts 83/100.

| label \ predicted | covered | contradicted | missing | recall |
|---|---|---|---|---|
| covered (120) | 109 | 6 | 5 | 91% |
| contradicted (32) | 2 | 26 | 4 | 81% |
| missing (48) | 0 | 9 | 39 | 81% |

| predicted | count | precision |
|---|---|---|
| covered | 111 | 98% |
| contradicted | 41 | 63% |
| missing | 48 | 81% |

What the 26 mistakes show:

- **Covered is trustworthy.** 109 of 111 covered calls were right. The two
  wrong ones were planted contradictions that looked like a paraphrase of the
  fact ("1.2 litres" against "2.7 litres", and "water lightly every day"
  against "soak thoroughly but less often"). Both had entailment about 0.8 and
  contradiction about 1.0, so a rule that takes a very high contradiction over a
  moderately high entailment would have caught them.
- **Contradicted is the weak label, as in the earlier tests.** Of 41
  contradicted calls, 15 were wrong. Nine were facts the draft never mentions:
  the model scores an unrelated passage as a contradiction (contradiction 0.9 or
  more, entailment 0) rather than neutral. For example "frozen for about a
  month" against a passage about fridge storage. The fix is not a higher
  threshold, since these score near 1. It needs a relevance gate, such as
  requiring the closest passage to be above a similarity floor before a
  contradiction counts, which this spike did not test.
- **Missed contradictions and misses of covered** were mostly loose
  paraphrase or a fact spread over a long pair of sentences ("pull it off the
  heat slightly early" against "take it off the heat a little before your
  target", entailment 0.02).
- 6 covered facts were called contradicted, again from a close but unrelated
  or differently framed passage ("Add the eggs once the water is already
  boiling" against the "bring to a rolling boil before you add anything"
  sentence, contradiction 1.0).

The run prints every mistake with its scores and the passage that caused it.

## What this does and does not show

- **The drafts are not real published pages.** The issue asked for one real
  published page per keyword. These drafts, and the facts, were written for the
  spike in a page-like style so that no third-party text is copied into the
  repository. The `page` drafts are cleaner and shorter (about 150 to 200 words)
  than real pages, and real pages will have more padding, tables and lists. The
  87% is likely higher than a real-page figure. Re-run on real public pages
  before relying on it.
- **Labels are one person's.** The author of the drafts also set the labels.
  They are not independent, and some "contradicted" cases are blunt reversals
  that a model finds easier than a subtle one.
- **Facts were written, not sampled.** They come from general knowledge of what
  AI answers say for each keyword. No search or AI service was called, so real
  fact phrasing, length and noise are untested.
- **One machine, under load.** Timings are not a server benchmark. The earlier
  figure of about 0.3 s per 36 pairs was not reproduced and not contradicted:
  this run had 90 pairs on a heavily loaded laptop.
- **Node only.** The browser (WebGPU) path, 8-bit quantised models and fp16
  were not run. The fp32 numbers here are the reference for those.
- **Number-range check, similarity floor and other thresholds** were not
  tried. Only the 0.5 rule from the issue was.
- **Small set.** 200 cases, 32 contradicted. A few cases move a percentage by a
  point or more.

## Fixtures

`packages/ai-match-spike/fixtures/*.json`, one per keyword: the keyword, ten
facts, and two drafts with a covered / contradicted / missing label for every
fact. Keywords: how long to boil an egg, how much water to drink a day, how to
start a vegetable garden, what is compound interest, how to jump start a car,
how many calories to eat to lose weight, how often to change engine oil, how
to remove a red wine stain, how long cooked rice lasts in the fridge, how long
to rest a steak.

## Reproduce

```bash
npm install
npm run spike -w @openoptimize/ai-match-spike
```
