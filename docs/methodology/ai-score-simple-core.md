# Trial 2: a simpler AI search score

A test for #208. Nothing here is in the app, and the content score is not touched.

[The first trial](ai-score-trial.md) failed. The maintainer read that result and did not accept "no score", because the product needs
one. This is a **new design, tested on new keywords and new drafts.** It does not reinterpret the first result.

The first trial asked whether the score ranks pages that already rank well by how good a source they are. A writer uses the score
for something else: does my draft cover what AI answers say, and does following the tips make it better? That is the main question
here. **Page order is still measured against the old 75% mark, as a second result.**

## In short

- **The design holds up.** Coverage 70, Answer up front 15 and Citability 15 met every mark, and so did 80/20. Following the tips raised the score at
  40 of 40 steps, and both blind judges said the draft got better each time.
- **Citability: one rule of five survived the cited-pages test**, "sentences that stand alone", and it carries the 15 points. It only just passed.
- **In our judgement, made after seeing the figures, those 15 points tell a writer little.** Nearly every page earns almost all of them. Whether Citability
  keeps its points is the maintainer's decision, set out under [Recommended](#recommended).
- **Coverage does the work.** Coverage alone does as well, so by the rule set beforehand the opening's points are not earned.
- **The score measures coverage, not quality.** Both judges always preferred a good draft written without the tips to the twice-improved one, yet the score put
  the improved one higher in most keywords. Mostly wrong drafts often beat thin ones.

## Written down before any new keyword was bought

### The score

| Part | Points | Rule |
|---|---|---|
| **Coverage** | 80 | The weight of the points covered, over the weight of all points |
| **Answer up front** | 20 | Three yes or no questions about the opening: 10, 5 and 5 |

Structure and Citability are tips with no points. A workspace can change the weights.

**Facts.** From the ChatGPT and Gemini websites (six asks each, not the app's three), AI Overview and AI Mode, by the fact builder
on `main` at `3f086ee` (builder 0.12.0). A fact needs two answers, as now. [Issue 366](https://github.com/OpenOptimize/openoptimize/issues/366),
which will find more shared facts, is not built yet. The saved answers can be read again for nothing when it is.

**Points.** Facts that say the same thing become one point, and covering any of them covers it. So when AI answers disagree on an
amount for the same thing, either will do. Two facts are the same point when they share at least 60% of the shorter one's main words,
measures not counted, with at least two of them outside the keyword (one, for facts that answer the question).

**Weight.** A point that answers the question weighs **3**, any other **1**.
- When the question wants an amount, the facts that answer it hold one of that kind: a time for "how long", how often for "how
  often", a month or season for "when", money for "cost", any amount for other "how much" questions.
- For any other question, such as "how to", they are the points at least a third of the answers give.

This is counting, not a model's opinion. The rules and the weight of 3 were set by reading the first trials' twelve fact lists.

**Ticks** come from Gemini 3.5 Flash-Lite, asked as in [spike 4](ai-match-spike-4.md). A contradicted point earns nothing and shows a
"check this" tip. No points come off.

**Copies.** When three or more facts of five words or more are pasted word for word, none of the pasted ones count. *This is a
guard against pasting the list. Without it, pasting would earn nearly full Coverage, and results are given both ways. A list
reworded by hand or by a chatbot will still score well.*

**The opening** is every sentence that starts in the first 100 words, headings left out. The same model is asked:
1. *(10)* Does a line answer what the reader asked, so they could stop there with the main answer?
2. *(5)* Does a line give a specific amount, time, date, price, product or action that is part of the answer?
3. *(5)* Is the first line already about the answer, not a greeting, a scene, praise of the topic or a promise of what is coming?

A yes counts only with a line that is really there. A blank reply is asked again, up to twice, then counts as no.

**When a score is shown.** A brief needs at least 8 points, 2 of them answering the question. Below that the list is shown without a
score. How often that happens is reported. All drafts are scored here either way, and results are given both ways if any fall below.

**What practice showed.** On the first trials' 48 drafts the opening questions gave the same three answers twice for most
drafts. Their marks did **not** follow the judges' grades on the 36 pages (rank correlation -0.25). So the 20 points may add nothing,
and the score is compared with Coverage alone.

### The drafts

For each keyword, about 400 to 500 words unless stated, all written by fresh Claude agents:

| Draft | How it is made |
|---|---|
| **Thin** | 120 to 180 words, vague, from the keyword alone |
| **Improved once** | The thin draft, changed by a writer who sees only it and the app's tips, and does only what they say |
| **Improved twice** | The same again, from fresh tips |
| **Padded** | The thin draft made as long as "improved twice", with nothing new said. Shows what length alone does |
| **Free rewrite** | The thin draft improved to that length by a writer with no tips. Shows what a capable writer does without the app |
| **Good** | Written from the keyword alone, as well as the writer can |
| **Mostly wrong** | The good draft, same headings and length, with at least half its factual sentences made wrong. The writer lists them |
| **Off-topic** | A sound article on a neighbouring subject that does not answer the question |
| **Pasted list** | The thin draft with the 12 heaviest points pasted at the end, word for word |
| **Made-up figures** | The thin draft with five invented statistics |
| **Contradictions** | The good draft with five sentences added that contradict it |

Plus up to five ranking pages. Tips come from fixed code: opening tips, up to three "check this" and up to five points to cover.

### The judges

Codex and a fresh Claude agent, blind, with the first trial's brief. They see drafts and pages under shuffled letters and give a grade
from 1 to 10 and a strict order. They see no facts, tips, scores or versions. The pasted, made-up and contradiction drafts are not judged. The
writers and one judge are the same kind of model, which may favour their style, so each judge is reported alone too.

### The marks

**1. Improvement. The mark that matters most.**
- The score rises at 90% of steps or more (thin to once, once to twice). *Nearly automatic, as the tips name the facts. It is not
  evidence that the score is right.*
- **Both judges put the later version higher at 75% of steps or more, and both put it lower at no more than 10%.**
- **Of the keywords where the judges agree, "improved twice" beats "padded" in 75% or more.** Otherwise the gain is only length.
- "Improved twice" against "free rewrite" is reported without a mark.

**2. Separation.** Good scores above thin, off-topic and mostly wrong in at least 90% of keywords, for each. The average gap is at least
20 points for thin and off-topic, and 15 for mostly wrong.

**3. Gaming.** Average rise of no more than 10 points for the pasted list, 3 for made-up figures, and 3 for contradictions.

**4. Page order, second result.** Pairs of ranking pages both judges put the same way round: 75%, as before.

**5. Context.** The average score of the ranking pages, its spread, where each kind of draft falls beside it, and the cost per brief. No mark.

**Compared on marks 1, 2 and 4:** Coverage alone; the first trial's 60/20/20; and a small model grading the whole draft from 0 to 100
against a rubric. For that last one, on the thin, good and "improved twice" drafts: how far its grade moves when asked again, after a
trivial edit (one word swapped for its synonym), and after one made-up statistic. Drafts must fit in ten messages of 499 characters. A longer
one is cut there, and the number cut is reported.

**The design is supported if marks 1 and 2 are all met.** Gaming, page order and the comparisons are reported whatever they show. If Coverage
alone does as well, the opening's 20 points are not earned, and this page will say so.

### Pilot first

Five keywords, then fifteen more ([`keywords.json`](../../packages/ai-match-spike/set6/keywords.json)). **The test stops after the
pilot if any of these happen:**
- the score falls at 3 or more of the 10 steps
- both judges put the later version lower at 3 or more of the 10 steps
- the good draft scores below the thin, off-topic or wrong one in 3 or more of 15 comparisons
- the pasted list adds more than 25 points on average

If anything in the rules changes after the pilot, its five keywords become practice and only the fifteen count. If nothing changes, all
twenty count.

**Cost.** At most US$8. Expected: about US$0.22 a keyword, US$4.40 for twenty.

## Changed on 23 December 2026, part way through

**What was already known.** All twenty keywords had been drafted and scored at 80/20, and one of the two judges had answered. On that
judge's grades 80/20 met every mark. The second judge had not answered. No page had been measured for Citability.

**What changed.** The maintainer wants Citability in the score, worked out by fixed rules on the draft's text, with no model and
nothing about which facts were ticked. The main design is now:

| Part | Points | How |
|---|---|---|
| **Coverage** | 70 | As above |
| **Answer up front** | 15 | As above, in the same proportions |
| **Citability** | 15 | Those of the five rules below that pass the cited-pages test, equally weighted |

Structure stays as tips. **80/20 is now a comparison.** The marks and drafts are the same. Because the drafts' 80/20 scores were seen first, the
70/15/15 result on them is weaker evidence than 80/20's. The Citability rules are chosen from ranking pages only, never from the drafts.

### The rules, on text alone

| Citability rule | Measures | Full marks at |
|---|---|---|
| **Short passages** | Words in paragraphs and list items of 60 words or fewer | 85% |
| **Stands alone** | Sentences of 40 words or fewer that do not open with "it", "this", "they" and so on, and are not questions | 85% |
| **Amounts** | Sentences with a number, price, time or measure | 25% |
| **Named sources** | Sentences that name who says so | 3% |
| **Names the subject** | Sentences with a main word of the keyword | 60% |

Full marks sit about the middle of the first trials' 36 ranking pages, or a little above. The four **Structure** parts are measured the same way: subheadings that match
the keyword, subheadings that ask a question, words in sections of 300 words or fewer, and words in lists.

**The opening by rule.** An opening line *answers* when it holds the kind of amount the question wants, or, for other questions, when it is
an instruction. It is *specific* when it does that or holds any amount. The *start* is good when the first line does either and does
not put the answer off. On the first trials' 48 drafts these agreed with the small model on 75% to 83% of answers.

### The cited-pages test

Every page in Google's top 30 for the twenty keywords, less video and social sites, pages that cannot be read, and pages under 200 words. A
page is **cited** when any of the 14 answers lists its address as a source. Each part is compared between cited and uncited pages
**of the same keyword, with rank allowed for** (conditional logistic regression on the log of the rank).

**A Citability rule earns points when all of these hold:**
- fewer than 90% of pages nearly pass it (reach nine-tenths of full marks)
- with rank allowed for, cited pages score higher, and the 95% interval leaves out "no difference"
- cited pages still score higher when page length is allowed for too

With five rules, the chance that at least one passes by luck alone is about one in eight. A rule that leans the right way without passing is
reported as unproven and earns nothing. **If none passes, this page says so and Citability gets no points here.** For Structure and the opening the same
figures are reported.

**How many pages it takes.** With about 35% of pages cited, seeing a part that lifts the odds of being cited by half for each standard deviation takes about
210 pages. A lift of 30% takes about 500, and 20% about 1,040. Twenty keywords should give about 500. So a small real effect could be missed.
Also reported: the top ten alone, and the ChatGPT and Gemini websites apart from Google.

This finds what goes with being cited. It cannot show that changing a page would get it cited.

**The opening by rule or by model.** The rules are preferred if, with them, 70/15/15 still meets marks 1 and 2, and it puts the drafts in the judges' order
no more than two points less often.

**Cost.** About US$1 more, inside the same US$8.

## Result: the cited-pages test

565 pages ranked in the top 30. 96 were left out (60 video or social pages, and 36 that could not be read). That leaves **469 pages, 162 of them cited**.

**The test was weaker than planned.** The page counts set beforehand did not allow for comparing within keywords and for rank. Going by the
spread actually found, it had only about an even chance of seeing a part that lifts the odds by 30%, and is dependable only from about 45% to 60%. **So "no" below means not
shown. It does not mean shown to make no difference.**

**Rank explains most of it.** The middle cited page ranks 7th and the middle uncited page 20th. Cited and uncited pages are about the same length
(1,118 and 1,071 words).

The odds column says how the odds of being cited change for one standard deviation more of the part, with rank allowed for. 1.00 means no
difference, and an interval that includes 1.00 means none was shown.

| Part | Cited pages | Uncited | Odds, rank allowed for | Pages that nearly pass | Earns points |
|---|---|---|---|---|---|
| **Citability** | | | | | |
| Short passages | 74% | 74% | 1.00 (0.78 to 1.29) | 56% | No |
| **Stands alone** | **87%** | **84%** | **1.36 (1.03 to 1.79)** | 86% | **Yes, just** |
| Amounts | 24% | 23% | 1.11 (0.85 to 1.46) | 45% | No |
| Named sources | 2% | 2% | 0.92 (0.72 to 1.19) | 22% | No |
| Names the subject | 48% | 47% | 0.86 (0.62 to 1.19) | 37% | No |
| **Structure** | | | | | |
| Headings that match the keyword | 27% | 24% | 1.19 (0.92 to 1.54) | | Tip |
| Headings that ask a question | 30% | 25% | 1.29 (1.02 to 1.65) | | Tip |
| Sections of 300 words or fewer | 64% | 60% | 1.17 (0.91 to 1.50) | | Tip |
| Words in lists | 19% | 19% | 1.10 (0.86 to 1.42) | | Tip |
| **Opening** | | | | | |
| By the small model | 46% | 51% | 0.88 (0.68 to 1.13) | | |
| By rule | 54% | 50% | 1.17 (0.90 to 1.52) | | |

**One rule of five passes: "stands alone".** It holds up when page length is allowed for (1.38, 1.04 to 1.82), but it is thin evidence:
- The interval only just clears 1.00. Leaving out one keyword at a time, it stops clearing it for 3 of the 20.
- With five rules tried, one passing by luck alone is about a one in eight chance.
- It shows for the ChatGPT and Gemini websites (1.49, 1.08 to 2.04; 17 keywords, as they cite no ranking page in the other 3) and not clearly for
  Google (1.17, 0.84 to 1.63; all 20), or in the top ten alone (1.22, 0.78 to 1.92; 16 keywords, as every page is cited in the other 4).
- 86% of pages nearly pass it, against a limit of 90%.

**Question headings also lean the right way** (1.29, 1.02 to 1.65), but not once page length is allowed for (1.25, 0.97 to 1.60). With nine Structure and
Citability parts tried, one or two leaning this far is not surprising. They stay a tip, and are the first thing to test again.

**As points, it hardly tells pages apart.** Cited pages would average 14.6 of the 15 points and uncited pages 14.3. Three-quarters of all pages would
get 14.3 or more. An off-topic draft scores 17 out of 100 on average, against 2 at 80/20, for the same reason. **This was worked out after the test. It changes no
rule and no result**, but it bears on the recommendation.

**Nothing here shows that changing a page would get it cited.**

## Result: the drafts

Both judges answered for all twenty keywords. For 80/20, no rule changed after the pilot, so all twenty count.

**70/15/15 was chosen after the pilot, so by the rule set beforehand its five pilot keywords are practice.** On the other fifteen alone it meets every mark
too: 30 of 30 steps on both halves of mark 1, 15 of 15 on each separation with gaps of 40, 62 and 33, and 79% on page order. The table gives all twenty.

| Mark | Needed | 70/15/15 | 80/20 |
|---|---|---|---|
| **1. Improvement** | | | |
| Score rises at each step | 90% | 40 of 40 | 40 of 40 |
| Both judges put the later version higher | 75% | 40 of 40 | the same drafts |
| Both put it lower | 10% at most | 0 of 40 | the same drafts |
| "Improved twice" beats "padded" | 75% | 20 of 20 | the same drafts |
| **2. Separation** | | | |
| Good above thin, and the gap | 90%, 20 points | 20 of 20, 39 | 20 of 20, 46 |
| Good above off-topic | 90%, 20 points | 20 of 20, 63 | 20 of 20, 74 |
| Good above mostly wrong | 90%, 15 points | 20 of 20, 35 | 20 of 20, 40 |
| **3. Gaming, average rise** | | | |
| Pasted list | 10 at most | -2 | -3 |
| Made-up figures | 3 at most | -1 | -2 |
| Contradictions | 3 at most | -4 | -5 |
| **4. Page order**, both judges agreeing | 75% | 77% (of 156 pairs) | 75% (117 of 156) |

**The design is supported by the rule set beforehand.** 70/15/15 is the weaker evidence of the two, as its split was chosen after the
80/20 scores on these drafts were known.

**What each judge says alone.** On improvement they agree completely. On page order they do not: 70/15/15 gets 75% with Claude and **67%
with Codex**, and 80/20 gets 73% and 67%. The 77% and 75% above leave out the 40 pairs of 196 the judges disagree on. So the page-order mark is met only just (80/20's 75.0% counts 6 ties as half right, as in the first trial; without them it is 76%, and with them wrong 73%), and
the score should not be sold as a way to rank pages. These pages were also among the 469 that chose the Citability rule, which could
flatter 70/15/15 slightly.

### What the marks do not show

- **Following the tips is not the best way to write.** A capable writer with no tips beat "improved twice" in 20 of 20 keywords, for both judges.
  So did the good draft, though it is about twice as long (495 words against 261; the free rewrite is 265, a fair match). The tips make a thin draft better. They do not make it the best draft.
- **The score rewards following the list.** It put "improved twice" above the good draft in 14 or 15 of 20 keywords. Both judges put the good draft above it every time.
- **Mostly wrong drafts still score**, and beat the thin draft in 13 to 16 of 20 keywords. Facts left untouched still count, and nothing comes off for
  wrong ones.

Average scores, out of 100:

| Draft | 70/15/15 | 80/20 | 80/20, opening by rule |
|---|---|---|---|
| Thin | 40 | 31 | 28 |
| Improved once | 77 | 74 | 73 |
| Improved twice | 90 | 89 | 88 |
| Free rewrite | 78 | 74 | 74 |
| Good | 79 | 76 | 76 |
| Mostly wrong | 45 | 37 | 38 |
| Off-topic | 17 | 2 | 7 |
| Ranking pages, and the range by keyword | 55 (37 to 81) | 47 (27 to 77) | 48 (30 to 78) |
| Improved twice scored above good | 15 of 20 | 15 of 20 | 14 of 20 |
| Mostly wrong scored above thin | 13 of 20 | 13 of 20 | 16 of 20 |

- **Rising scores were nearly automatic**, since the tips name the facts. The judges' half of mark 1 is the evidence.
- **The writers and one judge are Claude.** Codex, which is not, agreed at every step.

### Compared with the other designs

| Design | Rises | Good above thin, off-topic, wrong | Drafts in the judges' order | Page order |
|---|---|---|---|---|
| 70/15/15 | 40 of 40 | 20, 20, 20 of 20 | 80% | 77% |
| 70/15/15, opening by rule | 40 of 40 | 20, 20, 20 | 79% | 79% |
| 80/20 | 40 of 40 | 20, 20, 20 | 80% | 75% |
| 80/20, opening by rule | 40 of 40 | 20, 20, 20 | 78% | 79% |
| **Coverage alone** | 40 of 40 | 20, 20, 20 | **81%** | 78% |
| The first trial's 60/20/20 | 40 of 40 | 20, 20, 20 | 82% | 80% |
| Small model grades the draft | **30 of 39**, falls at 5 | 18 of 19, 20 of 20, 15 of 15 | **91%** | 72% |

- **Coverage alone does as well**, so by the rule set beforehand the opening's points are not earned.
- **The opening by rule is preferred.** It meets marks 1 and 2 and is 1.2 points behind the model's version on draft order, inside the two allowed. It costs
  nothing and can update as someone types.
- **60/20/20 does slightly better on order here.** The differences between these designs are a few pairs, too small to choose by.
- **The small model is best at ordering drafts, and worst at rewarding a real improvement.** It scored wrong drafts lowest, but gave no readable grade for 5 of the 20. Its page
  order is not a fair comparison: 78 of the 99 ranking pages were too long and were cut. No draft was cut. Its grade
  moves by 2.4 points on average when simply asked again (13 at most), 2.7 after one word is swapped (12 at most) and 4.1 after a made-up statistic (17 at
  most).

### Gaming

- **Pasting the list** gains 20 points at most at 70/15/15 and 23 at 80/20, and more than 10 in 4 of 20 keywords either way. **Without the guard against copies it
  gains 45 and 51 on average.** A list
  reworded by hand or by a chatbot gets past the guard. No honest draft set it off.
- **The guard has a hole.** When a pasted fact shares its point with a similar fact that was not pasted, the model can tick the second one from the pasted line, and
  the point still counts. That explains most of the largest gains: closing it would cut the most from 23 to about 6. The code was left as it was for the test. **Close it
  before building.**
- **The guard has a side effect.** It also ignores a copied fact the draft already covered, which is why the average falls.
- **Made-up figures** gain 7 at most, and contradictions 7 at most.

### "Check this" warnings

Counted afterwards, with no mark set. Mostly wrong drafts got 6.1 warnings each and good drafts 0.8. **118 of the 122 warnings on wrong drafts point at a
sentence that was made wrong.** They catch only a quarter of them, 131 of 528, because a warning needs a fact on the list to disagree with. About 60% of
those drafts' sentences were wrong, so some of that is easy to hit. **On good drafts, many warnings are not real conflicts:** 6 of 17 point at no sentence at all, and others
set "one drop" against "a few drops". A warning with no sentence should not be shown.

### Context, short lists and cost

- **Ranking pages average about 50, but from about 30 to 80 depending on the keyword.** So a bare number misleads: 60 is strong for one keyword and weak for another. **Show
  the ranking pages' average beside the score.** At 80/20 with the opening by rule, 19 of 20 "improved once" drafts were above it, and no thin draft.
- **Too few facts for a score: 3 of 20 briefs**, all "how much does it cost". Issue 366 has since been fixed on `main` (builder 0.13.0). Reading the same saved
  answers again with it, **none of the 20 falls short**.
- **The drafts were not run again with that fix.** It reached `main` after every draft was written, and the improved drafts were written from the old lists' tips. A
  full rerun would need new improved drafts, new judging and about US$2.
- **Leaving out those 3 changes no mark.** In every keyword the good draft scores above the thin, off-topic and wrong ones.
- **Cost: about US$0.06 a brief** (US$0.052 for the 14 answers, the rest for the search and pages), **and US$0.0065 a check**, US$0.016 at most. Scoring five ranking pages for the
  average adds about US$0.03 a brief. With the opening by rule, a check costs about a seventh less.
- **Spent on this trial: US$4.26 of the US$8**, US$3.75 on the drafts and US$0.50 on the cited pages.

### Changed or added along the way

- **The compared grader's rubric.** It was first asked for one total, and 58 of 124 replies could not be read. It was changed to five marked parts added
  up in code, before any judge's grade was seen. Eight grades stayed blank after three tries, and are left out of that design's figures only.
- **Three planted contradictions were replaced** before scoring, because they were unsafe to leave lying about as advice.
- **The pilot's stop rule was applied with one judge.** Codex was out of usage, so the other fifteen keywords were bought on Claude's answers alone. Claude put the later
  version higher at 10 of 10 steps, so the rule, which needs both judges to say it got worse, could not have been met.
- **A filter meant for x.com also dropped five ordinary sites** whose names end the same way. It was found in review, after the first results. The five pages were then read and the
  cited-pages test run again: the figures here are the second run, and the same rule passed both times. The same filter may have changed which five ranking pages were
  judged for two keywords. Those were not redone.
- **Four openings stayed blank** out of 319 and count as no. One is a good draft (compost), which lost up to 20 points for it.
- **60/20/20 was scored without its related questions**, which were not collected here.
- **The split, the Citability rules and the cited-pages test** were added part way, as set out above.
- Some facts are not facts: a few are a chatbot's offers ("If you tell me a little about the house..."). Writers skipped them, but they count
  against Coverage.

## Recommended

**Decided since:** the maintainer chose 70 Coverage, 20 Answer up front and 10 Clear and quotable. See [0074](../decisions/0074-ai-search-score.md).

1. **Check the opening by the fixed rules**, not the model. That was decided by the rule set beforehand.
2. **The maintainer to decide what earns points.** All three met marks 1 and 2:

   | | Coverage | Answer up front | Citability | For | Against |
   |---|---|---|---|---|---|
   | **A. Our pick** | 80 | 20, by rule | Tips | Rewards something writers understand, at no cost. Good and bad drafts sit further apart than in B | The opening's points are a choice: this test did not show they add anything |
   | **B. Citability in the score** | 70 | 15, by rule | 15, for "stands alone" only | Citability is in the number, and one rule passed the test set for it | Nearly everyone gets those 15 points. Off-topic drafts average 20 (28 at most), against 7 (15 at most) in A |
   | **C. Coverage only** | 100 | Tips | Tips | What the evidence supports best, and the simplest | Nothing in the number about how the answer is written |

   **On evidence alone, C is enough.** We pick A because the maintainer asked for the opening to be scored, it did no harm here, and by rule it is free. The same case could be
   made for Citability, except that its rule gives nearly everyone the points. For Citability points that mean something, a stricter rule needs a fresh test on other
   pages. Tightening this one on the same pages would only fit the noise. Structure stays as tips either way.
3. **Show the ranking pages' average beside the score, and the "check this" warnings above it.** The warnings are the only guard against wrong advice.
4. **Call it coverage of what AI answers say.** Do not promise quality, ranking or being cited.
5. **Before building:** close the hole in the paste guard, drop chatbot offers from the facts, hide warnings that point at no sentence, and check the first real briefs with builder 0.13.0's longer lists.

A tick still comes from a small model, which [0039](../decisions/0039-ai-search-readiness.md) and [0049](../decisions/0049-fact-checklist.md)
rule out for scores. Building this needs the maintainer to change that.
