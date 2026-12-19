# Spike: running the AI fact matcher on the server

Issue [#203](https://github.com/OpenOptimize/openoptimize/issues/203). This
checks the cost and accuracy of the matcher planned for the AI search score
before the matcher package is built. The script and fixtures are in
`packages/ai-match-spike/` and are throwaway.

**Verdict: not good enough to build #206 on as it stands.** On hand-written
drafts the matcher was right 88.0% of the time. Re-run on real published pages,
with facts sampled from real AI answers, it was right 50.4% of the time on the
pages and 74.6% on drafts with planted contradictions (58.5% overall, 354
cases). On published pages it found under half the facts a person found
(covered recall 44%), and every one of its 53 contradiction flags there was
wrong. A similarity floor helps a little but cannot fix this. If #206 goes ahead
with these models, show only "covered" (82% precision on pages), show the rest
as "not found", and do not flag contradictions. See [Real pages](#real-pages).

## What was run

1. Split the draft into sentences, then add every adjacent sentence pair as a
   passage. A line break also ends a sentence, so a real page's headings and
   list items stand alone; the hand-written drafts have no line breaks.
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

## Real pages

Added for the real-page check the issue asked for. `npm run real` in the
package runs it and prints every table below. The hand-written set is run again
in the same command, so the two are side by side.

### The test set

- **Keywords:** 10 everyday how-to and fact keywords, none from the
  hand-written set: how to clean a cast iron pan, how long to cook a whole
  chicken, how to unblock a drain, how often to water indoor plants, how to get
  rid of mould in the bathroom, how much sleep do adults need, how to change a
  flat tyre, what is a good credit score in australia, how long does paint take
  to dry, how to descale a kettle.
- **Facts:** sampled on 20 December 2026 with the brief builder's AI-answer step
  from #210 (builder 0.8.0, at `a2d6c35`), AU settings: Google's AI Overview, AI
  Mode, and ChatGPT, Perplexity, Gemini and Claude three times each. All 14
  answers came back for every keyword. The builder kept 10 to 70 facts per
  keyword; the test set takes the first 12 in the builder's order (most backed
  first), or all 10 for the sleep keyword. They are used as the builder gave
  them, junk included: 5 of the 118 are page titles ("How to unblock a drain |
  …"), and many are fragments ("Lug Wrench: To remove the lug nuts.").
- **Pages:** for each keyword, the first two organic results (by rank, from the
  builder's cached search) that are not video or social sites and that read as
  200 to 3,500 words. Read through the builder's own fetch and extractor: a
  plain fetch first, Firecrawl only when that fails (6 of the 20 pages when
  they were read). One
  top result refused both and one read too thin, so both were passed over. The
  pages run from 366 to 2,044 words. Only the address, fetch date, a SHA-256
  hash of the extracted text and its sentence count are committed. The script
  reads each page once, pins the text under the git-ignored `.cache/`, and
  leaves out (and lists) any page whose text no longer matches the hash.
- **Planted drafts:** one per keyword, 83 to 144 words, written for this test.
  Each covers some facts, contradicts three to seven of them (a changed figure, the
  opposite advice), and leaves the rest out. They are committed.
- **Labels:** every fact against every draft, 354 cases: 162 covered, 56
  contradicted, 136 missing. Three fresh agents (Claude, one per group of
  keywords) labelled them from the page text, the planted drafts and the facts
  only, with the sentence numbers that cover or contradict each fact. They
  never saw the matcher's output, and the labels were frozen before the
  matcher was first run on the set. The author of this spike then read every
  covered and contradicted label against its sentences and spot-checked the
  missing ones, and changed 3 of the 354; each change is in the keyword's
  `notes`, with other arguable cases. Only 6 of the 236 page cases are
  contradictions, so the page figures for that label rest on very few cases.

### Results

The same pipeline and rule as above (entailment 0.5, contradiction 0.5), and
the same rule with a similarity floor: a contradiction counts only if its
passage's bge similarity to the fact is at least 0.65. The floor was chosen on
the hand-written set alone (0.65 and 0.7 tied for best there; the lower keeps
more contradictions), before the real set was run, then tested on it.

| set | cases | no floor | floor 0.65 |
|---|---|---|---|
| Hand-written (above) | 200 | 176, 88.0% | 179, 89.5% |
| Real, all drafts | 354 | 207, 58.5% | 215, 60.7% |
| Real, published pages | 236 | 119, 50.4% | 132, 55.9% |
| Real, planted drafts | 118 | 88, 74.6% | 83, 70.3% |

By label, real set, all drafts:

| label | recall, no floor | precision, no floor | recall, floor 0.65 | precision, floor 0.65 |
|---|---|---|---|---|
| covered (162) | 54% (87) | 85% (87/102) | 54% | 85% |
| contradicted (56) | 68% (38) | 40% (38/96) | 59% (33) | 43% (33/77) |
| missing (136) | 60% (82) | 53% (82/156) | 70% (95) | 54% (95/175) |

Published pages only: covered recall 44% (50/113), precision 82% (50/61).
Contradicted: 0 of the 6 found, and 53 false flags with no floor (39 with
0.65), spread over nine of the ten keywords. Planted drafts only: covered 74% recall
and 90% precision, contradicted 76% recall and 88% precision with no floor (66%
and 87% with the floor).

| real set, rows label, no floor | covered | contradicted | missing |
|---|---|---|---|
| covered | 87 | 12 | 63 |
| contradicted | 7 | 38 | 11 |
| missing | 8 | 46 | 82 |

Floor sweep (accuracy; contradicted recall / precision):

| floor | hand-written | hand-written contradicted | real | real contradicted |
|---|---|---|---|---|
| none | 88.0% | 84% / 69% | 58.5% | 68% / 40% |
| 0.6 | 88.0% | 84% / 69% | 59.6% | 64% / 41% |
| 0.65 | 89.5% | 84% / 75% | 60.7% | 59% / 43% |
| 0.7 | 89.5% | 84% / 75% | 61.3% | 50% / 46% |
| 0.75 | 87.5% | 69% / 76% | 62.4% | 29% / 50% |
| 0.8 | 85.0% | 47% / 88% | 61.6% | 11% / 46% |
| 0.85 | 80.5% | 13% / 100% | 61.3% | 4% / 100% |

Entailment threshold for covered, with the 0.65 floor (accuracy; covered
recall / precision). Lowering it finds a few more covered facts on real pages
at some cost in precision, and does not change the picture:

| threshold | hand-written | hand-written covered | real | real covered | published pages | pages covered |
|---|---|---|---|---|---|---|
| 0.1 | 88.5% | 91% / 96% | 61.3% | 57% / 82% | 57.2% | 50% / 79% |
| 0.3 | 88.5% | 91% / 96% | 60.2% | 54% / 83% | 55.1% | 45% / 78% |
| 0.5 | 89.5% | 91% / 98% | 60.7% | 54% / 85% | 55.9% | 44% / 82% |
| 0.7 | 89.5% | 91% / 98% | 60.7% | 53% / 86% | 55.9% | 43% / 83% |

### Why

- **Missed facts are both retrieval and the entailment model.** Of the 63
  covered facts on published pages that the matcher did not call covered, 22
  had every sentence the labeller cited among the three passages it was shown,
  and the entailment score was still low, often near 0, for a plain
  restatement with a different frame or a little more or less detail (a page
  saying adults need seven or more hours a night against "Adults aged 18–60
  should get at least 7 hours.", entailment 0.006). In the other 41 at least
  one cited sentence was not among the three closest passages; often the
  labeller cited several sentences that each say part of the fact, and the
  matcher saw only some of them. On the planted drafts it is mostly the
  entailment model (10 against 2). The hand-written drafts were written to
  match their facts closely, which hid both.
- **A floor cannot separate the contradictions.** On the real set, the best
  contradicting passage of a true contradiction had a similarity of 0.56 to
  0.86, and that of a false flag on a published page 0.53 to 0.83: the same
  range. A floor high enough to drop most false flags drops most true ones too.
  On the hand-written set the false flags were further away, which is why the
  floor looked useful there.
- **Pages argue.** A page that quotes a claim to call it a myth is read as
  stating it (the cast-iron page on soap, entailment 0.99).
- **The facts disagree with each other.** Sampled facts for one keyword
  include "Touch Dry: 1–2 hours." and "Touch Dry: 6–8 hours." (different paints,
  with the paint lost), and "Let it sit for at least an hour." beside "30–60
  minutes". No page can cover both, and a person labelling them calls one a
  contradiction. This is a fact-extraction problem for #204 and #206, whatever
  the matcher.

### What to do for #206

- Do not ship three labels on these models. If #206 goes ahead now, show a fact
  as covered only when entailment is 0.5 or more, show everything else as "not
  found", and do not show "contradicted".
- If contradictions are shown at all, use the 0.65 floor: it was the best on
  the hand-written set and lifts real accuracy from 58.5% to 60.7%, but it still
  leaves 44 wrong flags in 77 on the real set.
- Leave the entailment threshold at 0.5 (lower thresholds barely help, above).
- Worth testing before the AI score (#208) rests on this, in rough order:
  cleaning the facts (drop titles, strip "Label:" prefixes, keep the subject a
  fragment lost, and never keep two facts that contradict each other);
  passages with their heading and neighbouring sentences; a larger entailment
  model. A language model judging each fact would likely do better, but the
  score must stay deterministic with no LLM in the scorer (`AGENTS.md`), so
  where such a judgement would sit is a decision for the maintainer.

### Spend

Sampling the AI answers cost US$2.04 through DataForSEO (US$0.18 to US$0.25 a
keyword), plus US$0.04 for the ten searches and US$0.007 for six Firecrawl
page reads: US$2.09 in all. Everything is cached under `.cache/`, so a re-run
costs nothing. On a fresh clone the only spend is Firecrawl reads for pages a
plain fetch cannot read: about six, more if a site has started blocking plain
fetches. Timing and memory were not measured again.

## What this does and does not show

The points below are about the hand-written set. The real-page set answers
the first and fourth; its own limits are in [Real pages](#real-pages).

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

`packages/ai-match-spike/real/*.json`, one per keyword: the keyword, its
sampled facts (with the answers that back each), the two pages (address, fetch
date, hash, sentence count and a label with sentence numbers for every fact),
the planted draft with its labels, and notes on arguable labels.

## Reproduce

```bash
cd packages/ai-match-spike
npm install
npm test
npm run spike   # cost, and the hand-written set
npm run real    # the hand-written and real sets side by side, with the floor
```

`npm run real` reads the pages through the backend's Python environment, so
it needs `uv` and the backend installed (`npm run setup`). With
`FIRECRAWL_API_KEY` set, a page that a plain fetch cannot read is read through
Firecrawl; without it, that page is listed as unread and left out, and the
failed read is not cached, so a later run with the key still tries it. The
pinned text goes under `OPENOPTIMIZE_CACHE_DIR` or the repository's `.cache/`;
the script refuses a cache folder inside the repository anywhere else. Pages
are named by sentence number, never quoted, in the mistakes it prints and in
`JSON_OUT`.
