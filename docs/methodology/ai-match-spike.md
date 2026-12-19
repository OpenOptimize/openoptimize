# Spike: running the AI fact matcher on the server

Issue [#203](https://github.com/OpenOptimize/openoptimize/issues/203). This
checks the cost and accuracy of the matcher planned for the AI search score
before the matcher package is built. The script and fixtures are in
`packages/ai-match-spike/` and are throwaway.

**The real-page check is still outstanding.** The issue asks for one real
published page per keyword, with facts taken from public AI answers. The test
set here uses drafts and facts written for the spike, so the accuracy figure
below is a figure for clean, page-style text, not for real pages. It is probably
higher than a real-page figure; re-run the same script on real pages before
relying on it.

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
other agent sessions and was busy throughout: the load average read about 30 on
10 cores when checked during the earlier runs, 9 at the start of the final run
and 43 at its end (the script logs both). The timings are therefore slow and
noisy. Treat them as an upper bound on this machine, not a server number. The
model files were already in the operating system's page cache from earlier
runs, so the load time is a warm-cache figure; a fresh container will be
slower.

## Cost

Final run (the script prints memory in MiB):

| measure | value |
|---|---|
| Model load alone, files already on disk and cached | 1.8 s |
| Process start to models loaded (includes starting node and importing the libraries) | 1.9 s |
| First 1,000-word draft against 30 facts, right after load | 11.0 s |
| Process start to first draft matched | 12.9 s |
| Memory (RSS) before load | 84 MiB |
| Memory with both models loaded, before any inference | 2,101 MiB |
| Memory after the first draft | 1,291 MiB |
| Memory after the timing runs, and after a forced garbage collection | 1,045 MiB |
| Peak memory, whole run | 2,173 MiB |

Model loading alone brings the process to about 2.1 GiB, before any inference.
That is far more than the model files (831 MiB on disk: 127 MiB and 704 MiB),
so a worker should be sized for about 2.2 GiB, not for the file size. The cause
was not investigated. Memory after the first draft and after the timing runs
differed a lot between runs (the earlier runs measured 2,175 and 883 MiB, then
1,519 MiB), and a forced garbage collection changed nothing, so it is probably
the allocator returning memory under load. Only the 2.1 to 2.2 GiB peak is a
reliable number. The one-off model download is not in these figures.

The first full draft took 11.0 s here, much longer than the median 4.8 s of the
timed runs, and it was 4.2 s in the previous run. Under this load, treat the
cold first draft as "a few seconds to over ten seconds".

Time per draft, 30 facts, median of 5 runs:

| words | passages | NLI pairs | embed | NLI | total | min to max | CPU time |
|---|---|---|---|---|---|---|---|
| 1,011 | 135 | 90 | 1.4 s | 3.4 s | 4.8 s | 4.6 to 6.8 s | 23.4 s |
| 3,005 | 397 | 90 | 5.4 s | 5.1 s | 11.9 s | 9.0 to 16.6 s | 41.3 s |

The NLI step is always 90 pairs (30 facts × 3 passages), but its time depends on
how long the chosen passages are, and it is noisy under load. The 3,000-word row
varied from 9 to 17 s within one run, and two earlier runs measured 6.7 s and
9.5 s for the same draft, so read it as "roughly 7 to 17 s on a busy laptop",
not as 11.9 s. Embedding grew with draft length, about 4× for 3× the words in
the final run (2.3× in an earlier one). CPU time is higher than wall time because
onnxruntime spreads work across cores. Re-measure on the real server size
before setting a budget.

Sorting NLI pairs by length and batching them (batch of 8) looked faster than one
at a time: a `BATCH=1 TIMING_ONLY=1` run measured about 9 s for 1,000 words
against about 5 s at batch 8. That was not a controlled comparison (different
load) and the figure is not in the checked-in output.

The timing drafts are built from fixture text. The 3,000-word draft cycles the
1,600 words of page drafts, so its text repeats and its passages are not all
distinct. It tests cost, not accuracy.

## Accuracy

Test set: 10 keywords, 10 facts each, 2 drafts each, 200 labelled fact ×
draft cases. Per keyword, the `page` draft is a page-style write-up of 142 to 179
words that covers 6 to 8 of the 10 facts and leaves the rest out. The `planted`
draft is the same text with three or four sentences changed to contradict facts
(32 contradicted labels in all) and one changed to cover a fact the first left
out.

**176 of 200 right (88.0%).** Page drafts 91/100, planted drafts 85/100.

| label \ predicted | covered | contradicted | missing | recall |
|---|---|---|---|---|
| covered (120) | 109 | 4 | 7 | 91% |
| contradicted (32) | 2 | 27 | 3 | 84% |
| missing (48) | 0 | 8 | 40 | 83% |

| predicted | count | precision |
|---|---|---|
| covered | 111 | 98% |
| contradicted | 39 | 69% |
| missing | 50 | 80% |

What the 24 mistakes show. In the run's mistake list, E and C are the best
entailment and best contradiction over the fact's 3 passages. They can come from
different passages, so one line can show a high E and a high C (the passage
printed is the one that drove the call):

- **Covered is trustworthy.** 109 of 111 covered calls were right. The two wrong
  ones were planted contradictions that read like a paraphrase of the fact ("1.2
  litres" against "2.7 litres", and "water lightly every day" against "soak
  thoroughly but less often"). Both had entailment about 0.8 and contradiction
  about 1.0. A rule that lets a very high contradiction override a moderate
  entailment might catch them, but it was not tried and could cost correct
  covered calls.
- **Contradicted is the weak label, as in the earlier tests.** Of 39 contradicted
  calls, 12 were wrong. Eight were facts the draft never mentions: the model
  scores an unrelated passage as a contradiction (contradiction 0.91 or more,
  entailment 0) rather than neutral. For example "frozen for about a month"
  against a sentence about three to four days in the fridge. Most of these score
  near 1, so a higher threshold would fix few of them. A relevance gate, such as
  requiring the closest passage to clear a similarity floor before a
  contradiction counts, is the idea to test next. This spike did not test it.
- **Four covered facts were called contradicted**, by a close but differently
  framed passage: "Add the eggs once the water is already boiling" against the
  ice-water sentence, "Press a cloth on the stain to soak it up" against the
  cold-water rinse sentence, "Salt piled on a fresh stain pulls the wine out"
  against the opening sentence of the page draft (contradiction 1.0 or 0.98), and
  "Resting for more than about ten minutes lets a steak go cold" against a
  planted sentence about one minute of rest.
- **Missed calls were of two kinds.** Seven covered facts were called missing:
  loose paraphrase the model did not entail ("pull it off the heat slightly
  early" against "take it off the heat a little before your target", entailment
  0.02). Three contradictions were missed: debt "does not apply", "almost none of
  it comes from food", and "put the item straight in the dryer", with
  contradiction 0.05 or less.

## ## What this does and does not show

- **The drafts are not real published pages.** They were written for the spike
  in a page-like style, so that no third-party text is copied into the
  repository. They are shorter and cleaner than real pages, and real pages will
  have more padding, tables and lists. The accuracy is likely higher than a
  real-page figure.
- **Labels are one person's.** The author of the drafts also set the labels. They
  are not independent, and some contradicted cases are blunt reversals that a
  model finds easier than a subtle one. An independent review of the labels
  found three arguable labels; the facts or drafts were reworded
  and a fourth planted draft was edited to stop contradicting itself. One label is
  still arguable: in the compound-interest planted draft, "money roughly doubles
  in ten years" is labelled missing although the rule of 72 in the draft implies
  it with one division, which an NLI model does not do.
- **The 200 cases are not 200 independent samples.** Each planted draft is its
  page draft with four or five sentences changed, so most cases share text and labels in
  pairs. Only 32 cases are contradicted.
- **Facts were written, not sampled.** The author wrote them from general knowledge of
  the topic. No search or AI service was called and no AI answer was consulted, so real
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
