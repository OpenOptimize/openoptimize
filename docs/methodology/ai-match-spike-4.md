# Spike 4: ticks the app makes and the writer can overrule

Refs [#206](https://github.com/OpenOptimize/openoptimize/issues/206). Follows [spike 3](ai-match-spike-3.md), whose
results stand as they are. Code and data are in `packages/ai-match-spike/`. This is a test: nothing here is in the app.

## What changed, and why

Spike 3 asked for 90% precision, and nothing passed. **The mark below is lower because of a product decision made after
those results were known,** not because of anything new in the evidence. The maintainer's view is that a writer would
mind ticking every fact by hand more than unticking the odd wrong one. So the design tested here is automatic ticks that
the writer can overrule, made by a small, cheap model that an ordinary self-hosted install can use.

## The pass mark, set before testing

This section, the [labelling rule](ai-match-labels-2.md) and the five new keywords were committed before any model was
run for this spike and before any new fact or page was fetched.

A model passes only if all of these hold on the new keywords, **on all drafts and on published pages alone**:

1. **"Covered" is right at least 80% of the time (precision), and finds at least 80% of the covered facts (recall).**
2. **The share of facts covered is within 10 points of the truth on an average draft.** This is the size of the miss on
   each draft, up or down, averaged over the drafts.
3. **No more than 1 in 10 contradicted facts is counted as covered.** The count is given beside it.

A pass is on the figure itself. Counts are given so a narrow pass can be seen for what it is.

Also reported for each model, without a mark: cost and time for a full check, cost when only changed passages are
checked again, and how often the same text gets the same answer twice.

## The test

- **Practice:** all 17 keywords from spike 3. They have been looked at, so they choose the prompt, the number of
  sentences shown and which models go forward. They prove nothing on their own.
- **Final check:** five new keywords, picked because sources tend to disagree on them: how often should you wash your
  hair; how much water should you drink a day; how to get rid of ants in the kitchen; how long to boil eggs; how much does
  a bathroom renovation cost in australia. Each has its first three readable organic results, by the same limits as spike
  3, and one planted draft written before any model is run on them. They are checked once, after everything is frozen.
- **Facts:** at most 16 a keyword, chosen as in spike 3, after the ones too vague to check are dropped.
- **Labels:** by the new rule. Codex and Claude label every case without seeing each other's labels, and differences are
  settled before any model's answers are seen.

## Frozen before the final check

Chosen on the practice keywords and committed before any model saw the new ones.

- **How a check works.** For each fact, the draft's 10 closest sentences are found by shared words and amounts, with no
  model. Four facts at a time go to the model with their sentences. It answers covered, contradicted or missing for each,
  with sentence numbers. A fact it skips is asked about once more, alone. Everything after that is counting, in
  TypeScript (`packages/ai-match-spike/src/m4/`).
- **Wording:** the third version in `src/m4/pack.ts`. Three were tried on practice keywords. It is the same for every
  model.
- **Models:** GPT-5.4 nano, GPT-6 Luna and Gemini 3.5 Flash-Lite through DataForSEO; Gemma 4 E4B (four facts at a time)
  and Qwen 3.5 4B (one at a time) on our own hardware. Spike 3's trained mix, unchanged, for comparison. Claude Sonnet,
  reading whole drafts as in spike 3, as a reference only.
- **Dropped on practice:** Claude Haiku 5.5 (78% precision, 16 of 74 contradicted facts ticked) and Gemini 3.1
  Flash-Lite (80% precision, 11 of 74), both on the second wording and half the practice keywords.
- **The score's two structure parts:** the rules in `src/m4/structure.ts`.

## Result

**Gemini 3.5 Flash-Lite meets the mark,** on all drafts and on published pages alone. In the planned check it was the only
small model that did. Asked a second time, it passed again. GPT-6 Luna failed the first time and passed the second. The app already uses it, through the DataForSEO connection an install already has, so it needs no new key.

New keywords, all 20 drafts (320 facts), then the 15 published pages alone (240 facts):

| model | right when it ticks | covered facts it finds | average miss in share covered | contradicted facts ticked | meets the mark |
|---|---|---|---|---|---|
| **The mark** | **80%** | **80%** | **10 points** | **1 in 10** | |
| **Gemini 3.5 Flash-Lite** | 84% (140/167); pages 83% | 89% (140/158); pages 87% | 7.2; pages 8.3 | 1 of 33 | **yes** |
| GPT-6 Luna | 84% (130/155); pages 83% | 82% (130/158); pages 77% | 9.1; pages 9.6 | 2 of 33 | no, pages miss on recall |
| GPT-5.4 nano | 83% (132/160); pages 81% | 84% (132/158); pages 83% | 10.6; pages 12.1 | 0 of 33 | no, share covered is too far out |
| Gemma 4 E4B, run here | 82% (125/153); pages 81% | 79% (125/158); pages 79% | 9.1; pages 9.6 | 2 of 33 | no, misses by a point |
| Qwen 3.5 4B, run here | 78% (125/161); pages 75% | 79% (125/158); pages 76% | 11.6; pages 12.1 | 3 of 33 | no |
| Spike 3's trained mix, no language model | 90% (79/88); pages 90% | 50% (79/158); pages 51% | 23.8; pages 23.3 | 1 of 33 | no |
| Claude Sonnet, reference only | 90% (154/171); pages 90% | 97% (154/158); pages 98% | 4.7; pages 4.6 | 2 of 33 | no: 2 of 14 on pages |

Sonnet is far more accurate, and fails only on the count of contradicted facts on pages, where 2 of 14 is over the line.

**Most of Gemini's wrong ticks are near misses.** Of its 27, one was a contradicted fact. Typical ones: "put them in cold
water" ticked for "transfer to ice water"; "dry hair doesn't need washing as often" ticked for "1–2 times a week".

## How sure is this?

It is a pass, but not a wide one.

- **It holds on a second asking.** All 80 requests were sent again: 82% / 89%, and 81% / 87% on pages. Luna got 84% / 84%, and
  84% / 80% on pages, which just passes, so it is close behind. GPT-5.4 nano failed both times.
- **It rests on how strict the labels are.** Codex read the rule more strictly than Claude, and they disagreed on 43 of
  320 cases (87% agreement). On the 277 cases where they agreed, Gemini gets 85% / 90%. By Claude's labels alone it gets
  87% / 90%. **By Codex's labels alone it gets 71% / 88% and fails**, as does every small model here.
- **Disputed labels were settled by a majority of three readings:** mine by the rule, Codex's second look, and a fresh
  Claude agent that was not told who had said what. The fresh agent agreed with mine on 35 of 43 and with Codex on 14. The
  majority changed six of mine. Two of the three readers were Claude models, so this leans towards Claude's reading.
  `set4/settling-held-out.json` has every vote. This was done before any model was run on the new keywords.
- **Five keywords are few.** This shows Gemini passing on these five, and is weaker evidence about the next one. Taken one
  at a time, hair washing fails on all its drafts (76% right), and three of the five fail on pages alone. Drawing the five
  keywords again at random 5,000 times, Gemini passes 94% of the time on all drafts and 55% on pages. Drawing drafts
  instead gives 86% and 51%. On pages, one more contradicted fact ticked would fail it (2 of 14).
- **On the 17 practice keywords** the same settings gave 81% / 84% and 9 of 128 contradicted facts ticked. Those keywords
  chose the settings, so this is a check that the new ones were not a fluke, not extra proof.
- **The wording of the request matters a lot.** The first, stricter wording found only 65% to 76% of covered facts
  (a few points of that were requests
  refused for being one character too long). A change of model or wording needs this test run again.

## Cost, time and repeatability

One full check is one draft against 16 facts, four requests. For the paid models, time is the slowest of a draft's four
requests, with any repeats for blank answers added, which is how long a check would take with all four sent at once. It leaves out any wait for a free slot, and it
was not measured in the app.

| model | cost of a full check | typical time | slowest | same ticks when asked twice |
|---|---|---|---|---|
| Gemini 3.5 Flash-Lite | US$0.0044 | 4.5 s | 43 s | 317 of 320 |
| GPT-6 Luna | US$0.0033 | 11 s | 20 s | 296 of 320 |
| GPT-5.4 nano | US$0.0048 | 11 s | 25 s | 289 of 320 |
| Gemma 4 E4B, on one graphics card | none | 8 s, one request at a time | 15 s | not asked twice |
| Gemma 4 E4B, processor only | none | about 1.5 minutes, see below | | not asked twice |
| Qwen 3.5 4B, on one graphics card | none | 11 s, one fact at a time | 15 s | not asked twice |

- **About 230 full checks cost US$1** with Gemini.
- **Checking only what changed should cost about half.** A request is paid for again only when something in it changed.
  Rewording one sentence changes 48% of the requests, and adding one changes 34%. That was counted, not bought: about
  US$0.002 assumes those requests cost the same as the rest, blank answers included. It is not less because each request
  shows up to 10 sentences for each of four facts.
- **The same text gives the same answer in practice, because answers are kept.** The same request is read from the cache,
  so a tick does not move until its sentences do. Asked afresh, Gemini moved the share covered by 0.9 points on average
  and 6 at most.
- **Gemini gives some requests a blank answer and charges for it.** It gives a blank again if asked the same thing, so the
  facts are asked about one at a time. That added 19 requests to 80, and is in the cost and time above.
- **The processor-only time is a rough guide.** It rests on four requests of 20 to 23 seconds each, on a 16-core server
  that was busy with other work. The run then stopped with an Ollama error that was not traced, and a second try failed
  too. **So a local model without a graphics card is not shown to be realistic.**
- **The draft leaves the server.** The sentences go to DataForSEO and on to Google. The app would have to say so. Gemma is
  the choice for an install that cannot accept that.

## Facts dropped as too vague

Codex and Claude agreed on 399 of 411 facts. **On the new keywords 19 of the 143 facts the builder kept were too vague to
check (13%),** such as "Listen to your body" and "Fine, thin, or oily hair". On the practice keywords it was 12 of 268 (4%).

**The builder does not do this yet.** These results only hold in the app if it drops such facts too, when the brief is
built. Without that, writers would see facts nobody could tick with confidence.

The either-or rule changed five of the practice labels from missing to covered.

## The score, on real drafts

Coverage 70, the answer up front 15, easy to quote 15. A model only says which sentences state which fact; the rest is
counting:

- **Coverage:** the share of facts ticked. A contradicted fact earns nothing.
- **The answer up front:** of the three facts that most AI answers agree on, how many are ticked with at least one of their
  sentences starting in the first 100 words.
- **Easy to quote:** of the facts ticked, how many have a closest sentence of 40 words or fewer that does not open by
  pointing back ("It", "This", "They"). The closest is the one sharing most words with the fact, of those the model named.

| draft | score | coverage | up front | easy to quote | with Gemini's ticks |
|---|---|---|---|---|---|
| ants: written draft | 74 | 44 (10 of 16) | 15 (3 of 3) | 15 (10 of 10) | 78 |
| eggs: written draft | 68 | 48 (11 of 16) | 5 (1 of 3) | 15 (11 of 11) | 68 |
| bathroom: page 1 | 64 | 44 (10 of 16) | 5 (1 of 3) | 15 (10 of 10) | 59 |
| ants: page 2 | 59 | 44 (10 of 16) | 0 (0 of 3) | 15 (10 of 10) | 57 |
| water: page 1 | 53 | 39 (9 of 16) | 0 (0 of 3) | 13 (8 of 9) | 54 |
| bathroom: page 3 | 41 | 26 (6 of 16) | 0 (0 of 3) | 15 (6 of 6) | 41 |
| hair: page 1 | 31 | 22 (5 of 16) | 0 (0 of 3) | 9 (3 of 5) | 54 |

Over all 20 drafts the average is 52, from 31 to 74. Gemini's score is 5.5 points from the true one on average: within 5
on 15 drafts, and more than 10 out on three. The worst is the last row, 23 points too high.

**What does not feel right yet:**

- **Easy to quote hardly separates drafts.** It averages 13 of 15, so nearly every draft gets it. A draft with one ticked
  fact could earn all 15. It should either be stricter or carry less weight.
- **Both structure parts are rough when a fact takes several sentences.** One early sentence earns the answer up front even
  if the rest comes later. One short sentence earns easy to quote even if it holds only part of the fact. Either can be
  generous, and a good second sentence is not looked at.
- **Published pages rarely earn the answer up front.** The page text we keep often starts with menus,
  bylines and introductions, so this is harsher on pages than it would be on a draft in the editor.
- **A draft with wrong advice can still score well.** The eggs draft scores 68 with four facts contradicted. The app should
  show those as warnings beside the score.
- **Pages that already rank on the first page score about 50.** A writer who sees 55 may think it is poor. The score needs a
  comparison with ranking pages, or it will read as a bad mark.

## Recommendation

1. **Use Gemini 3.5 Flash-Lite,** through the existing DataForSEO connection, for automatic ticks the writer can overrule.
   It is quicker than Luna and far steadier when asked twice.
2. **Offer Gemma 4 E4B later** for installs that want no outside service. It misses by a point, needs a graphics card to
   be quick, and needs its own check.
3. **Have the builder drop facts that are too vague,** before or with this.
4. **Show contradicted facts as "check this", never as an error.** Gemini's flags were right 28 times out of 40,
   but only 9 out of 18 on published pages.
   One flag named no sentence. The app should drop any tick or flag that cannot show its sentence.
5. **Rework "easy to quote" before the score is shown.**

**Rules this would change, for the maintainer to decide:**

- AGENTS.md says the score has no language model or network call in it. Here a language model decides the ticks, and the
  ticks feed the number. The content score is not touched.
- [Decision 0039](../decisions/0039-ai-search-readiness.md) gives AI search advice no number.
- [Decision 0049](../decisions/0049-fact-checklist.md) has the writer tick every fact, with no automatic labels and no
  number.

## Limits

- The practice keywords were seen before, and three wordings were tried on them. With the second, Gemini was right 88% of the
  time on the half it was tuned on and 75% on the other half. The third, used here, was written after seeing both halves.
  The practice answers are not in the repository, so practice figures cannot be worked out again from it.
- The planted drafts were written by the same Claude session that built the test.
- Sonnet ran as an agent on whole drafts, not through the app, so it has no cost or time here.
- For the new keywords, and ten of the 17 practice ones, the language models answered with their web search switched off, to
  save money. Google's own AI answers were still used, and those do draw on the web.
- **Where facts come from has changed since.** Briefs will use ChatGPT and Gemini through DataForSEO's LLM Scraper, with
  Google's AI Overview and AI Mode, and drop Claude and Perplexity. The facts here were collected before that, through the
  models' own interfaces. Of the 80 facts tested on the new keywords, 20 came only from Claude or Perplexity. On the other
  60, Gemini gets 83% (109/131) / 87% (109/125), so the result does not rest on the dropped sources. Facts from the
  scraper may be worded differently, and that was not tested.
- Local models used Ollama. Qwen 3.5 4B left out fact letters when given four facts at a time, so it was asked one at a
  time. It still left two of the 320 unanswered, counted as missing. It would fail with both right.
- Spent: US$2.83 of the US$3 allowed. Facts and pages for the new keywords US$0.21, choosing settings US$2.12, the final
  check twice US$0.50.
- **Licences:** Gemma 4 and Qwen 3.5 are Apache-2.0.
- **After the check,** a review found three bugs in the scripts: a range such as "1-3" was read as its two ends, a repeat
  request could run over the length limit, and part of a run could be marked a pass. With them fixed, the saved answers were
  read again at no cost, and no tick changed.
