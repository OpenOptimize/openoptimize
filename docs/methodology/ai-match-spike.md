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
LGPL-3.0-or-later libvips binaries, which the spike never uses. The spike is not a
workspace of the root package, so none of this reaches the root install, CI or a
build. Decision 0026 would allow the LGPL packages as unmodified installed
packages, but a real matcher package should avoid `sharp` altogether.

## Hardware

Apple M1 Pro, 10 cores, 32 GiB, macOS, Node 22.23. The machine was shared with
other agent sessions and was busy throughout: the script logs the load average
at the start and end of a run. Four runs logged a start, between 9 and 30, and
two logged an end, 32 and 43, on 10 cores. The timings are therefore slow and noisy.
Treat them as an upper bound on this machine, not a server number. The model
files were already in the operating system's page cache from earlier runs, so
the load time is a warm-cache figure; a fresh container will be slower.

## Cost

Final run (the script prints memory in MiB; load average 29.5 at the start, 32.3
at the end):

| measure | value |
|---|---|
| Model load alone, files already on disk and cached | 2.3 s |
| Process start to models loaded (includes starting node and importing the libraries; 1.6 to 2.5 s across three runs) | 2.5 s |
| First 1,000-word draft against 30 facts, right after load | 5.8 s |
| Process start to first draft matched | 8.3 s |
| Memory (RSS) before load | 85 MiB |
| Memory with both models loaded, before any inference | 1,564 MiB |
| Memory after the first draft | 1,177 MiB |
| Memory after the timing runs, and after a forced garbage collection | 947 MiB |
| Peak memory, whole run | 1,704 MiB |

Memory varied a lot between runs, so size for the worst one. Runs 1 and 2 used
earlier versions of the script (same matching logic, fewer measurements; run 1
used batches of 12 with no length sorting). Runs 3 to 5 used the checked-in code,
up to output-only changes (MiB labels, a load-average line at the end, a
renamed peak-memory label) and a `flatMap` to `map` fix that behaves the same.
The fixtures were also edited between runs, which is why accuracy moved from 174
(runs 1 and 2) to 175 (run 3) to 176 (runs 4 and 5); the timing inputs were the same apart from one word ("toward" to
"towards") in a draft that the 3,000-word timing text cycles through. Across five runs, memory with both models loaded and no inference yet was
1,564 to 2,101 MiB, and peak memory was 1,704 to 2,211 MiB (1.7 to 2.2 GiB). Model
files are 831 MiB on disk (127 MiB and 704 MiB), so the process needs about 1.9 times that once loaded and 2.1 to 2.7 times
at peak. The cause of the gap and of the run-to-run
variation was not investigated. Memory after the first draft and after the timing
runs also moved (after the first draft 1,177 to 2,175 MiB, after the timing runs
883 to 1,519 MiB), and a forced garbage collection changed nothing in the last
three runs. Do not read the post-run figures as a steady-state size. A worker
should be given about 2.5 GiB until this is understood. The one-off model
download is not in these figures.

The first full draft took 4.2 to 11.0 s across the runs that timed it, against a
median of about 5 s for the later timed runs. Under this load, treat the cold
first draft as "a few seconds to over ten seconds".

Time per draft, 30 facts, median of 5 runs, final run:

| words | passages | NLI pairs | embed | NLI | total | min to max | CPU time |
|---|---|---|---|---|---|---|---|
| 1,011 | 135 | 90 | 1.4 s | 3.7 s | 5.2 s | 5.0 to 5.6 s | 23.8 s |
| 3,005 | 397 | 90 | 4.0 s | 4.1 s | 8.2 s | 7.1 to 8.8 s | 34.4 s |

The NLI step is always 90 pairs (30 facts × 3 passages), but its time depends on
how long the chosen passages are, and it is noisy under load. Across the five
runs the median for 1,000 words was 4.8 to 7.3 s, and for 3,000 words it was 6.7,
8.2, 9.5, 11.9 and 12.7 s (one run varied from 9 to 17 s within itself; the 7.3 s
and 9.5 s come from run 1, which used a different batching setup). Read the
3,000-word figure as "roughly 7 to 17 s on a busy laptop". Embedding grew with
draft length, 2.3× to 4.8× for 3× the words. CPU time is higher than wall time
because onnxruntime spreads work across cores. Re-measure on the real server size
before setting a budget.

Sorting NLI pairs by length and batching them (batch of 8) looked faster than one
at a time: a `BATCH=1 TIMING_ONLY=1` run measured about 9 s for 1,000 words
against about 5 s at batch 8. That was not a controlled comparison (different
load) and the figure is not in the recorded runs.

The timing drafts are built from fixture text. The 3,000-word draft cycles the
1,600 words of page drafts, so its text repeats and its passages are not all
distinct. It tests cost, not accuracy.

## Accuracy

Test set: 10 keywords, 10 facts each, 2 drafts each, 200 labelled fact ×
draft cases. Per keyword, the `page` draft is a page-style write-up of 142 to 179
words that covers 6 to 8 of the 10 facts and leaves the rest out. The `planted`
draft is the same text with three or four sentences changed to contradict facts
(32 contradicted labels in all) and one changed to cover a fact the first left
out. In one draft (wine stain) a fifth sentence was reworded so the draft no longer
contradicts itself.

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
- **Contradicted is the weak label, as in the early test
  on four hand-written keywords, where about one contradiction flag in three
  was wrong.** Of 39 contradicted
  calls, 12 were wrong. Eight were facts labelled missing (six distinct facts,
  two of them in both drafts). In seven of the eight, no passage states the fact,
  yet the model scores one as a contradiction (0.92 or more, entailment 0) rather
  than neutral. Some are on the same topic ("frozen for about a month" against a
  sentence about three to four days in the fridge), some are a different method
  for the same job ("baking soda paste" against a peroxide and dish soap mix). The
  eighth ("pour the resting juices back", 0.91) is matched against a sentence
  pair that
  contains a planted sentence about the juices, and is arguable. Most of these
  score near 1, so a higher
  threshold would fix few of them. A relevance gate, such as requiring the closest
  passage to clear a similarity floor before a contradiction counts, is the idea
  to test next. This spike did not test it.
- **Four covered facts were called contradicted**, by a close but differently
  framed passage: "Add the eggs once the water is already boiling" against the
  ice-water sentence, "Press a cloth on the stain to soak it up" against the
  cold-water rinse sentence, "Salt piled on a fresh stain pulls the wine out"
  against the opening two-sentence pair of the page draft (contradiction 1.0; the
  cloth example scored 0.98), and
  "Resting for more than about ten minutes lets a steak go cold" against a
  planted sentence about one minute of rest.
- **Seven covered facts were called missing, and the misses are worse than
  "loose paraphrase".** They are five distinct facts, and the model gave low
  entailment to looser paraphrases, close ones and even near-verbatim matches: "If the stalled
  car does not start straight away, wait and try again" against "if it does not
  start, wait a minute and try again" (0.04, in both jump-start drafts), "Starting
  early matters because growth builds on itself" against "starting early beats
  starting big" (0), "Salt piled on a fresh stain pulls the wine out" against a
  close paraphrase ("a thick layer of salt ... to draw the wine out") in one
  planted draft (0.01), and "pull it off the
  heat slightly early" against "take it off the heat a little before your target"
  (0.02, in both steak drafts). The egg case ("add the eggs once the water is
  already boiling") may be
  a retrieval miss rather than low entailment; the run prints only the most
  entailing passage of the three, so this was not checked. A low entailment score
  is therefore weak evidence that a fact is absent, and covered recall (91%) is
  the figure to watch on real pages.
- **Three contradictions were missed:** debt "does not apply", "almost none of it
  comes from food", and "put the item straight in the dryer", with contradiction
  0.05 or less.

## What this does and does not show

- **The drafts are not real published pages.** They were written for the spike
  in a page-like style, so that no third-party text is copied into the
  repository. They are shorter and cleaner than real pages, and real pages will
  have more padding, tables and lists. The accuracy is likely higher than a
  real-page figure.
- **Labels are not independent.** The facts, drafts and labels were all written
  by the AI coding agent that ran the spike (Claude), not by a person. They
  are not independent, and some contradicted cases are blunt reversals that a
  model finds easier than a subtle one. An independent review of the labels
  found three arguable ones, which were fixed by rewording a fact and editing two
  drafts; separately, the wine-stain planted draft was edited to stop it
  contradicting itself. Some are
  still arguable. Compound-interest planted: "money roughly doubles in ten
  years" is labelled missing although the rule of 72 in the draft implies it with
  one division, which an NLI model does not do; the draft also keeps the formula
  with a compounding frequency while another sentence says frequency makes no
  difference. Boil-egg planted: "about eight minutes gives a jammy centre" is
  labelled covered, but the changed sentence saying six minutes is already hard
  sits awkwardly with it. Rest-steak planted: "pour the resting juices back" is
  labelled missing, but the planted sentence saying resting makes no difference
  to the juices arguably contradicts it.
- **The 200 cases are not 200 independent samples.** Each planted draft is its
  page draft with four or five sentences changed, so most cases share text and
  labels in
  pairs. Only 32 cases are contradicted.
- **Facts were written, not sampled.** The agent wrote them from its general
  knowledge of the topic, which is model-generated text, not public AI answers.
  No search or AI service was called and no AI answer was consulted, so real
  fact phrasing, length and noise are untested.
- **One machine, under load.** Timings are not a server benchmark.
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
to remove a red wine stain, how long does cooked rice last in the fridge, how long
to rest a steak. `npm test` in the package checks their shape.

## Reproduce

```bash
cd packages/ai-match-spike
npm install
npm test
npm run spike
```
