# Trial 2: a simpler AI search score

A test for #208. Nothing here is in the app, and the content score is not touched.

[The first trial](ai-score-trial.md) failed. The maintainer read that result and did not accept "no score", because the product needs
one. This is a **new design, tested on new keywords and new drafts.** It does not reinterpret the first result.

The first trial asked whether the score ranks pages that already rank well by how good a source they are. A writer uses the score
for something else: does my draft cover what AI answers say, and does following the tips make it better? That is the main question
here. **Page order is still measured against the old 75% mark, as a second result.**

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

565 pages ranked in the top 30. 101 were left out (65 video or social pages, and 36 that could not be read). That leaves **464 pages, 159 of them cited**, so an
effect that lifts the odds by about 30% for each standard deviation could be seen, and a smaller one could be missed.

**Rank explains most of it.** The middle cited page ranks 7th and the middle uncited page 20th. Cited and uncited pages are about the same length
(1,120 and 1,073 words).

The odds column says how the odds of being cited change for one standard deviation more of the part, with rank allowed for. 1.00 means no
difference, and an interval that includes 1.00 means none was shown.

| Part | Cited pages | Uncited | Odds, rank allowed for | Pages that nearly pass | Earns points |
|---|---|---|---|---|---|
| **Citability** | | | | | |
| Short passages | 74% | 74% | 1.00 (0.78 to 1.29) | 56% | No |
| **Stands alone** | **87%** | **85%** | **1.38 (1.04 to 1.82)** | 87% | **Yes, just** |
| Amounts | 24% | 24% | 1.11 (0.84 to 1.45) | 45% | No |
| Named sources | 2% | 2% | 0.92 (0.72 to 1.19) | 22% | No |
| Names the subject | 48% | 47% | 0.87 (0.63 to 1.20) | 36% | No |
| **Structure** | | | | | |
| Headings that match the keyword | 27% | 24% | 1.16 (0.89 to 1.51) | | Tip |
| Headings that ask a question | 30% | 25% | 1.26 (0.99 to 1.61) | | Tip |
| Sections of 300 words or fewer | 64% | 60% | 1.15 (0.90 to 1.48) | | Tip |
| Words in lists | 19% | 19% | 1.07 (0.83 to 1.39) | | Tip |
| **Opening** | | | | | |
| By the small model | 46% | 51% | 0.89 (0.69 to 1.14) | | |
| By rule | 55% | 50% | 1.18 (0.91 to 1.54) | | |

**One rule of five passes: "stands alone".** It holds up when page length is allowed for (1.39, 1.05 to 1.85), but it is thin evidence:
- The interval only just clears 1.00. Leaving out one keyword at a time, it stops clearing it for 3 of the 20.
- With five rules tried, one passing by luck alone is about a one in eight chance.
- It shows for the ChatGPT and Gemini websites (1.54, 1.12 to 2.13) and not clearly for Google (1.15, 0.83 to 1.60), or in the top ten alone (1.17,
  0.75 to 1.84).
- 87% of pages nearly pass it, against a limit of 90%.

**As points, it hardly tells pages apart.** Cited pages would average 14.6 of the 15 points and uncited pages 14.4. Three-quarters of all pages would
get 14.3 or more. An off-topic draft starts at about 15 out of 100 for the same reason. This was worked out after the test, so it changes no rule, but it bears on
the recommendation.

**Nothing here shows that changing a page would get it cited.**
