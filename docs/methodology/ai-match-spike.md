# Spike: running the AI fact matcher on the server

Issue [#203](https://github.com/OpenOptimize/openoptimize/issues/203). This
checks the cost and accuracy of the matcher planned for the AI search score
before the matcher package is built. The script and fixtures are in
`packages/ai-match-spike/` and are throwaway.

**The real-page check is still outstanding.** The issue asks for one real
published page per keyword, with facts taken from public AI answers. The test
set here uses drafts and facts written for the spike, so the accuracy figure
below is a figure for clean, page-style text, not for real pages. Treat it as an
upper bound until the same script is run on real pages.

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
Apache-2.0. The spike's own install also pulls in `sharp` (Apache-2.0) with
LGPL-3.0 libvips binaries, which the spike never uses. The spike is not a
workspace of the root package, so none of this reaches the root install, CI or a
build. Decision 0026 would allow the LGPL packages as unmodified installed
packages, but a real matcher package should avoid `sharp` altogether.

## Hardware

Apple M1 Pro, 10 cores, 32 GB, macOS, Node 22.23. The machine was shared with
other agent sessions. The script logs the load average only at the start of a
run. It was 11 at the start of the final run and had climbed to about 26 by the
end; earlier runs started at 29 to 35. The timings are therefore slow and noisy.
Treat them as an upper bound on this machine, not a server number.

## Cost

Final run:

| measure | value |
|---|---|
| Model load alone, files already on disk | 1.5 s |
| Process start to models loaded (includes starting node and importing the libraries) | 1.6 s |
| First 1,000-word draft against 30 facts, right after load | 4.2 s |
| Process start to first draft matched | 5.8 s |
| Memory (RSS) before load | 85 MB |
| Memory with both models loaded, before any inference | 2,099 MB |
| Memory after the first draft | 2,175 MB |
| Memory after the timing runs | 1,519 MB |
| Peak memory, whole run | 2,211 MB |

Model loading alone brings the process to about 2.1 GB, before any inference.
That is far more than the model files (about 0.87 GB on disk: 133 MB and
739 MB), so a server worker should be sized for about 2.2 GB, not for the file
size. The cause was not investigated. An earlier run of the same script showed
memory falling to 883 MB after the timing runs; the final run fell to 1,519 MB.
The fall is not stable and is probably down to when the allocator returned memory
under load, so only the 2.1 to 2.2 GB peak is a reliable number. The one-off model
download is not in these figures.

Time per draft, 30 facts, median of 5 runs:

| words | passages | NLI pairs | embed | NLI | total | min to max | CPU time |
|---|---|---|---|---|---|---|---|
| 1,011 | 135 | 90 | 1.4 s | 3.5 s | 4.9 s | 4.5 to 5.8 s | 22.7 s |
| 3,005 | 397 | 90 | 6.5 s | 5.3 s | 12.7 s | 7.8 to 15.1 s | 42.1 s |

The NLI step is always 90 pairs (30 facts × 3 passages), but its time depends on
how long the chosen passages are, and it is noisy under load. The 3,000-word row
varied by 2× between runs (7.8 to 15.1 s), and the previous run measured
6.7 s for the same draft, so read it as "roughly 5 to 15 s on a busy laptop", not
as 12.7 s. Embedding grew with draft length, about 2.3 to 4.7× for 3× the words
across the two runs. CPU time is higher than wall time because onnxruntime
spreads work across cores. Re-measure on the real server size before setting a
budget.

Batching NLI pairs by length (batch of 8) was faster than one at a time. A
`BATCH=1 TIMING_ONLY=1` run measured about 9 s for 1,000 words under load; that
figure is not part of the checked-in output.

The timing drafts are built from fixture text. The 3,000-word draft cycles the
1,600 words of page drafts, so its text repeats and its passages are not all
distinct. It tests cost, not accuracy.

## Accuracy

Test set: 10 keywords, 10 facts each, 2 drafts each, 200 labelled fact ×
draft cases. Per keyword, the `page` draft is a page-style write-up of 142 to 179
words that covers 6 to 8 of the 10 facts and leaves the rest out. The `planted`
draft is the same text with four sentences changed to contradict a fact and one
changed to cover a fact the first left out.

**175 of 200 right (87.5%).** Page drafts 91/100, planted drafts 84/100.

| label \ predicted | covered | contradicted | missing | recall |
|---|---|---|---|---|
| covered (120) | 109 | 5 | 6 | 91% |
| contradicted (32) | 2 | 27 | 3 | 84% |
| missing (48) | 0 | 9 | 39 | 81% |

| predicted | count | precision |
|---|---|---|
| covered | 111 | 98% |
| contradicted | 41 | 66% |
| missing | 48 | 81% |

What the 25 mistakes show:

- **Covered is trustworthy.** 109 of 111 covered calls were right. The two wrong
  ones were planted contradictions that read like a paraphrase of the fact ("1.2
  litres" against "2.7 litres", and "water lightly every day" against "soak
  thoroughly but less often"). Both had entailment about 0.8 and contradiction
  about 1.0. A rule that lets a very high contradiction override a moderate
  entailment might catch them, but it was not tried and could cost correct
  covered calls.
- **Contradicted is the weak label, as in the earlier tests.** Of 41 contradicted
  calls, 14 were wrong. Nine were facts the draft never mentions: the model
  scores an unrelated passage as a contradiction (contradiction 0.9 or more,
  entailment 0) rather than neutral. For example "frozen for about a month"
  against a sentence about three to four days in the fridge. A higher threshold
  would not fix these, since they score near 1. A relevance gate, such as
  requiring the closest passage to clear a similarity floor before a
  contradiction counts, is the idea to test next. This spike did not test it.
- **Five covered facts were called contradicted**, by a close but differently
  framed passage ("Salt piled on a fresh stain pulls the wine out" against the
  cold-water sentence, contradiction 1.0).
- **Missed calls** (6 covered and 3 contradicted facts called missing) were loose
  paraphrase, or a fact that sits across a long pair of sentences ("pull it off
  the heat slightly early" against "take it off the heat a little before your
  target", entailment 0.02).

The run prints every mistake with its scores and the passage that drove the
call: the most entailing passage, or the most contradicting one when the call was
contradicted.

## What this does and does not show

- **The drafts are not real published pages.** They were written for the spike
  in a page-like style, so that no third-party text is copied into the
  repository. They are shorter and cleaner than real pages, and real pages will
  have more padding, tables and lists. The accuracy is likely higher than a
  real-page figure.
- **Labels are one person's.** The author of the drafts also set the labels. They
  are not independent, and some contradicted cases are blunt reversals that a
  model finds easier than a subtle one. An independent review of the labels
  found three arguable ones; they were reworded or the draft changed.
- **The 200 cases are not 200 independent samples.** Each planted draft is its
  page draft with five sentences changed, so most cases share text and labels in
  pairs. Only 32 cases are contradicted.
- **Facts were written, not sampled.** They come from general knowledge of what
  AI answers say for each keyword. No search or AI service was called, so real
  fact phrasing, length and noise are untested.
- **One machine, under load.** Timings are not a server benchmark. An earlier
  note of about 0.3 s per 36 pairs was not reproduced here and was not checked.
- **Node only.** The browser (WebGPU) path, 8-bit quantised models and fp16
  were not run. The fp32 numbers here are the reference for those.
- **Number-range check, similarity floor and other thresholds** were not
  tried. Only the 0.5 rule from the issue was.

## Fixtures

`packages/ai-match-spike/fixtures/*.json`, one per keyword: the keyword, ten
facts, and two drafts with a covered / contradicted / missing label for every
fact. Keywords: how long to boil an egg, how much water to drink a day, how to
start a vegetable garden, what is compound interest, how to jump start a car,
how many calories to eat to lose weight, how often to change engine oil, how
to remove a red wine stain, how long cooked rice lasts in the fridge, how long
to rest a steak. `npm test` in the package checks their shape.

## Reproduce

```bash
cd packages/ai-match-spike
npm install
npm test
npm run spike
```
