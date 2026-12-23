# Trial: an AI search score in three groups

A test for #208. Nothing here is in the app. The maintainer chose three groups, **Coverage 60, Structure 20 and
Citability 20**, with weights a workspace can change as it can the content score's
([decision 0038](../decisions/0038-workspace-score-split.md)). The content score is not touched.

**Result: it did not work, and this score should not be shown as a number yet.** On the test pages it put the better page
first in 7 of 12 pairs (58%). The mark set beforehand was 75%, and guessing gets 50%. Coverage alone did better, 8.5 of 12.
A written draft about boiling eggs, with 4 wrong sentences in 14, scored 69, the highest of all 20. The ticks noticed 13 of the
17 wrong sentences in the written drafts, but the score takes nothing off for them. [The results](#results-on-the-test-drafts),
[why it failed](#looking-back-why-it-failed) and [what to do instead](#what-this-suggests) are below.

This page asks three things: does the score tell good drafts from weak ones, does each part earn its place, and does the
score hold up when the weights change or the list of facts is short?

## Written down before any draft was scored

Everything in this section was pushed before the first score was worked out.

### The drafts

- **Test: 20 drafts,** four for each of [spike 4](ai-match-spike-4.md)'s five final keywords: three published pages and
  one written draft. They are not unseen. Spike 4 scored them with an older formula and its results were read. No rule
  here may be changed after they are scored.
- **Practice: 28 drafts,** four for each of spike 3's seven held-out keywords. Rules may be fixed on these.
- **Ticks** are Gemini 3.5 Flash-Lite's saved answers from spike 4. Results are also worked out from the settled labels, to
  show what wrong ticks cost.
- **Headings** are read again from the saved pages by the brief builder's own reader. The written drafts have no headings,
  so they can't earn those points, and they hold wrong advice on purpose. **The marks below therefore apply to the 15
  published pages alone** (15 pairs; 21 pages and 21 pairs in practice). The written drafts are reported separately, as a
  check on whether wrong advice slips through.

### The first rules

"Words" are split at spaces. A "ticked" fact is one marked covered. Its **passage** is the sentence closest to the fact
among those the model named, by spike 4's word ranking (the first named, if none ranks). Its **block** is the paragraph or list item holding that sentence.

| Group | Part | Points | Rule |
|---|---|---|---|
| **Coverage, 60** | Facts covered | 60 | Each fact weighs as much as the number of AI answers that give it, up to 4. Points are the weight ticked over the weight of all facts. A contradicted fact earns nothing. |
| **Structure, 20** | Answer up front | 10 | 7 points: how many of the 3 facts most answers give (ties go to the brief's own order) are ticked with their passage starting in the first 100 words after the title, headings not counted. 3 points: the draft passes the app's own "Answers first" check. |
| | Headings match what people ask | 6 | A subheading matches when it is worded as a question (the app's own test) or shares at least half the main words of the keyword or of one of Google's "people also ask" questions. Full points when a quarter of subheadings match, and in proportion below that. No subheadings, no points. |
| | Clear sections | 4 | With fewer than 2 subheadings, 0. Otherwise, of all the words that are not headings, the share under a subheading in a section of 1 to 300 words. Any H2 or H3 starts a section. |
| **Citability, 20** | Makes sense on its own | 10 | Passage of 40 words or fewer that does not open by pointing back ("It", "This"). If the fact shares a main word with the keyword, the passage must too, so "cover them with water" fails and "cover the eggs with water" passes. |
| | Short passages | 5 | Block of 60 words or fewer. |
| | Specifics | 5 | Not tied to ticks. The share of the draft's sentences of 4 words or more that hold an amount, over the share of the brief's facts that hold one, up to 1. A topic with few numbers is not marked down. |

The first two Citability parts are a share of the ticked facts, **counted out of at least half the brief's facts.** Without
that floor, a draft with one good fact would earn nearly all 20.

**Nothing to measure.** If a part has nothing to measure (no fact in the brief holds an amount), its points are shared
across the rest of its group in proportion. The same happens to a part dropped after practice. If a brief has no facts, there is no score. A draft with nothing ticked is
measured, and gets 0 for Coverage and Citability. A group with a weight of 0 is still worked out and shown as advice, and
adds nothing.

The total is the three groups' shares times their weights, rounded once at the end.

### Good and weak, decided without the score

Two judges from different companies, Codex and a fresh Claude agent, each read the drafts' text with headings, under
random letters, one keyword at a time. They work from a folder holding only those files. They see no facts, ticks, scores,
addresses or rules, and not each other's answers. Their brief is
[`set5/judge.md`](../../packages/ai-match-spike/set5/judge.md). Each gives every draft a grade from 1 to 10 and puts the
four in order, best first, with no ties. Both judges' answers on the test drafts are pushed before those drafts are scored.

### What counts as working

- **Order:** of the pairs of drafts on one keyword that both judges put in the same order, the score agrees on at least
  **75%**. Tossing a coin gets 50%.
- **Across all drafts:** the rank correlation between the score and the judges' average grade is at least **0.5**.
- **It beats simpler numbers.** Coverage alone and word count alone are tested the same way. If Coverage alone agrees with
  the judges as well as the full score does, then Structure and Citability are not shown to help tell good from weak. They
  would be there only as advice worth points, and this page will say that.
- **Every part must spread.** A part where more than 70% of drafts get at least 90% of its points, or more than 70% get at
  most 10%, is not separating drafts. So is one that runs against the judges on the practice drafts. It is fixed or
  dropped on the practice drafts, in one round of fixes, and this page says so. The first two Citability parts are tested
  as a share of ticked facts, without the floor: spreading only because of the floor does not count. Each part's rank
  correlation with Coverage is given too, as a part that only repeats Coverage adds nothing.
- **Weights:** 60/20/20 against 70/15/15, 50/25/25 and 40/30/30, by how many pairs change order.
- **Short lists:** 3, 6 and 12 facts drawn at random from each draft's own list, 500 times each. The score may be shown
  from the length where 9 draws in 10 land within 10 points of the full list's score. The top three facts and the
  Specifics target are worked out again in every draw. Twelve of 16 is most of the list, so it will look steady whatever
  happens. The draws show the risk at 3 and 6, and flatter 12.
- **Examples:** the test pages with the highest, middle and lowest average grade from the judges. The two things to fix are
  the two parts losing the most points.

The frozen rules, with any fix, are pushed before the test drafts are scored. The test drafts are scored once.

## The one round of fixes, from the practice drafts

Pushed before the test drafts were scored. The practice pages (21) were scored by the first rules. The judges agreed with
each other on 14 of 21 pairs (rank correlation 0.60).

| Part | First rule, on practice pages | What was done |
|---|---|---|
| Facts covered | Average 52%, spread out | Kept |
| Answer up front | Ran against the judges (5 of 14 pairs, correlation -0.21) | **Changed.** Now the share of ticked facts whose passage starts in the first 30% of the draft, or the first 100 words if that is longer, out of at least half the brief's facts |
| Headings match | **Flat:** 76% of pages got at least 90% | **Changed.** A question mark alone no longer counts. Half the subheadings must share the main words of the keyword or a question people ask |
| Clear sections | Spread out, 11 of 14 pairs | Kept |
| Makes sense on its own | Spread out, 9 of 14 pairs | Kept |
| Short passages | **Flat:** 71% of pages got at least 90%. Shorter limits spread but still said nothing the judges agreed with | **Dropped.** Advice without points. Its 5 points are shared over the rest of Citability |
| Specifics | Ran against the judges (4.5 of 12 pairs, correlation -0.06) | **Changed.** Now the share of ticked passages that hold an amount, over the share of the brief's facts that do |

So the points inside the groups are: Structure 10, 6 and 4 as before; Citability 13.3 for making sense on its own and 6.7 for
specifics.

**These fixes were picked from about 30 variants on 21 pages, so the practice figures flatter them.** With the fixes the score
agrees with the judges on 11 of 14 pairs, the same as before them, and the correlation goes from 0.46 to 0.51. With the
written drafts included the fixes made things worse: 23 of 35 pairs, from 27.5. On pairs of a page and a written draft alone
that is 12 of 21, from 16.5.

## Results on the test drafts

Scored once, by the frozen rules. The judges agreed with each other on 12 of the 15 pairs of pages (rank correlation 0.82), so
they are a steady yardstick here.

| On the 15 published pages | Pairs in the judges' order | Correlation with their grades |
|---|---|---|
| **The score, 60/20/20** | **7 of 12 (58%). Mark: 75%. Failed** | **0.13. Mark: 0.5. Failed** |
| Coverage alone | 8.5 of 12 (71%) | 0.26 |
| Structure alone | 5 of 12 (42%) | -0.03 |
| Citability alone | 6.5 of 12 (54%) | 0.05 |
| Word count alone | 6 of 12 (50%) | 0.03 |
| The score from settled labels, not the model's ticks | 5 of 12 (42%) | -0.04 |

- **Better ticks are not shown to fix it.** With the settled labels the score does worse here (5 of 12) and slightly better in
  practice (12 of 14, from 11). Over both that is 17 of 26, against 18 with the model's ticks.
- **Structure and Citability are not shown to help.** Coverage alone matched the judges better than the full score.
  That lead is fragile: one of its pairs is a tie counted as half, and with the settled labels Coverage gets only 6 of 12.
- **The practice fixes did not carry over.** The first rules got 8 of 12 on these pages. Over practice and test together the
  first rules, which were fitted to neither (though spike 4's results on the test drafts had been read), got 19 of 26 (73%) and Coverage alone 18 of 26 (69%). That is the fairest single
  figure here, and it is still under the mark.
- **Twelve pairs is few.** A true rate anywhere from about 30% to 85% could give 7 of 12. This does not prove the score is
  useless. It fails to show that it works.
- **The judges graded how good a source is, not whether an AI engine quotes it.** Nobody here measured citations. All 15 pages
  also rank already, and got grades from 5.5 to 9, so telling them apart is a hard test.

### How each part spread

Shares are of ticked facts, without the floor of half the brief's facts, as the spread test asks. The floor changes two rows
most: as scored, "makes sense on its own" gets 8 of 12 (correlation 0.19) and "answer up front" 6.5 of 12 (-0.27).

| Part | Average | At least 90% | At most 10% | Pairs in the judges' order | Correlation with judges | With Coverage |
|---|---|---|---|---|---|---|
| Facts covered | 52% | 0% | 0% | 8.5 of 12 | 0.26 | |
| Answer up front | 41% | 7% | 20% | 5 of 12 | -0.31 | 0.04 |
| Headings match | 54% | 47% | 40% | 6.5 of 12 | 0.03 | -0.30 |
| Clear sections | 57% | 47% | 27% | 5.5 of 12 | 0.05 | -0.20 |
| Makes sense on its own | 72% | 20% | 0% | 7 of 12 | -0.06 | -0.20 |
| Specifics | 68% | 60% | 20% | 6 of 12 | -0.06 | -0.51 |
| Short passages (dropped) | 79% | 40% | 7% | 9.5 of 12 | 0.62 | 0.06 |

Every scored part spreads on these pages, but so did every part under the first rules, so the fixes can't take the credit.
Spreading is not the same as being right: no part of Structure or Citability clearly leans the judges' way. Short passages,
dropped after practice, did best here. In practice it did nothing (7.5 of 14 pairs, correlation -0.02), and part of its result
comes from table lines and headings counted as short passages: without them it gets 8 of 12 and 0.42. Putting it back now would
be tuning on the test.

### Wrong advice slips through

The five written drafts hold wrong advice on purpose. The judges graded them 2 to 3.5. The score gave them **38, 48, 62, 64 and
69**. The published pages got 41 to 68. Comparing drafts on the same keyword, the score put the published page above
the written draft in only **7 of 15** pairs (6.5 by the first rules). A mistake only loses the points for that one fact, and a
short draft that gets to the point collects the rest.

The ticks saw most of it. The model marked all 19 of the listed facts that these drafts contradict. (One mistake can
contradict several facts.) In practice it caught
32 of 44. Wrong advice that no fact covers can't be seen at all, as [the look back](#looking-back-why-it-failed) shows.

An automatic penalty is not a safe fix. The model also raised 18 such flags on 9 of the 15 published pages, and by the settled
labels 9 of the 18 are wrong. Others are right but not the page's fault, because **the fact list can contradict itself.** For
water it holds both 3.7 and 2.6 litres a day for men, each from 2 of the 14 answers. The page both judges liked best was ticked for
one and flagged for the other. No page can be right on both. A flag means "check this", not "this is wrong".

## Other weights

| Split | Pairs of pages that change order | Average move | Biggest move | Pairs in the judges' order |
|---|---|---|---|---|
| 60/20/20 | | | | 7 of 12 |
| 70/15/15 | 1 of 15 | 1.9 points | 5 | 7.5 of 12 |
| 50/25/25 | 0 of 15 | 2.2 | 5 | 7 of 12 |
| 40/30/30 | 1 of 15 | 3.9 | 9 | 6 of 12 |

The one change at 70/15/15 is a near tie becoming a tie. On the 21 practice pages no split changed any order. Letting a workspace change the weights is safe, and it makes little
difference. It would not rescue the score.

**A group with a weight of 0** is still worked out and shown as advice, adds nothing, and the other two add up to 100 as
they must in decision 0038. **A part with nothing to measure** passes its points to the rest of its group. **A whole group
with nothing to measure** can't happen once a brief has one fact. With no facts there is no score.

## Short lists of facts

How far the score moves when a brief has only some of its 16 facts, by random draws from the test pages. Lengths 8 and 10
were added to the plan to find where it settles.

| Facts | Average move | 9 draws in 10 move no more than | Within 10 points |
|---|---|---|---|
| 3 | 18.0 | 39 | 34% |
| 6 | 10.9 | 23 | 58% |
| 8 | 8.4 | 18 | 69% |
| 10 | 6.6 | 14 | 80% |
| 12 | 4.9 | 10 | 90% |

**Suggested minimum: 12 facts** before any number out of 100 is shown. That is the length the mark set beforehand gives, on
both sets. It is flattered, as 12 is most of 16. With fewer, show the list and the ticks ("4 of 6 facts covered") and no
score.

## Three examples

The test pages the judges put highest, middle and lowest. Four pages tie on the middle grade and this is the last of them in
file order. **These three happen to come out in the right order. The set as a whole does not:** a page graded 8.5 scored 43,
and the wrong egg advice, graded 3, scored 69.

| | Good | Middling | Weak |
|---|---|---|---|
| Keyword | how much water should you drink a day | how to get rid of ants in the kitchen | how to get rid of ants in the kitchen |
| Judges' grade | 9 | 8 | 5.5 |
| **Score** | **62** | **48** | **43** |
| Coverage | 36 of 60 | 38 of 60 | 27 of 60 |
| Structure | 11 of 20 | 1 of 20 | 3 of 20 |
| Citability | 15 of 20 | 9 of 20 | 13 of 20 |

What the writer would see:

- **Good.**
  1. "Check your daily amounts. Some AI answers say 3.7 litres for men and 2.7 for women. Others agree with you." (24 points are in
     all the facts not ticked.)
  2. "Give more of the facts you cover early. Most come after the first 30% of the page." (7 points)
- **Middling.**
  1. "Add what several AI answers mention: ant bait stations near trails, essential oils such as peppermint, and food-grade
     diatomaceous earth at entry points." (22 points in all the facts not ticked, about 14 in these three)
  2. "Move your facts up. Almost all of them come after the first 30% of the page." (9 points)
- **Weak.**
  1. "Add what several AI answers mention: ant bait stations near trails, and that ants carry the bait back to the colony."
     (33 points in all the facts not ticked, about 9 in these two)
  2. "Give more of the facts you cover early. Most come after the first 30% of the page." (8 points)

These tips show two risks. On the good page, a writer chasing points could swap sound figures for others. On the weak page the
model also flagged essential oils as contradicted, and the settled label says the page covers it. So a "check this" can be a false
alarm.

## Looking back: why it failed

**This section was worked out after the result, on the same drafts. It explains; it proves nothing, and it does not change the
result above.** Any new design needs new drafts.

### The egg draft that scored 69

| Where its points came from | Points |
|---|---|
| Coverage | 41.3 of 60 |
| Structure | 10.0 of 20 |
| Citability | 17.6 of 20 |

- **It earned nothing from its wrong sentences.** No fact in any of the five written drafts was ticked on a wrong sentence alone.
  The egg draft has 10 sound sentences out of 14, and those cover 11 of 16 facts.
- **The four wrong ones cost it about 14 points of Coverage, and nothing more:** 20 minutes for a hard egg, altitude makes no
  difference, tip them into warm water, no need for ice. Three lose the facts they contradict. The altitude one costs nothing.
- **Structure and Citability can't see them.** Most of their parts look only at facts that were ticked, which are the correct ones.
  So they don't reward wrong advice, but the sound sentences still earned full marks for Answer up front and
  17.6 of 20 for Citability.
- **Some wrong advice matches no fact.** I read the five drafts and counted 17 wrong sentences, and the reviewer
  agreed with them. (An eighteenth, that food does not count towards fluids, is arguable and left out.) A contradicted fact points
  at 13. The
  ants draft has the worst gap: it says to put bait where children can reach it, that bug spray beats bait, and that vinegar is
  safe on marble. No fact mentions any of those, so 3 of its 4 wrong sentences are invisible.

### Would another way of counting have helped?

- **A, take points away:** a contradicted fact loses its weight as well as not earning it.
- **B, only covered facts count:** Structure and Citability are multiplied by the share of facts covered.
- **C, hold the score back:** two or more contradicted facts, and the score stops at 40, with a warning.
- **A and B together.**

| Draft | Judges | Contradicted | As scored | A | B | C | A and B |
|---|---|---|---|---|---|---|---|
| Water, page 1 | 9 | 5 | 62 | 44 | 51 | 40 | 27 |
| Eggs, page 1 | 8.5 | 1 | 43 | 41 | 30 | 43 | 27 |
| Bathroom, page 1 | 8.5 | 0 | 68 | 68 | 51 | 68 | 51 |
| Hair, page 1 | 8.5 | 2 | 52 | 44 | 44 | 40 | 35 |
| Bathroom, page 2 | 8 | 2 | 61 | 55 | 44 | 40 | 34 |
| Water, page 2 | 8 | 0 | 47 | 47 | 38 | 47 | 38 |
| Water, page 3 | 8 | 0 | 44 | 44 | 36 | 44 | 36 |
| Ants, page 2 | 8 | 0 | 48 | 48 | 44 | 48 | 44 |
| Hair, page 3 | 7.5 | 0 | 57 | 57 | 47 | 57 | 47 |
| Eggs, page 3 | 7 | 1 | 65 | 60 | 54 | 65 | 46 |
| Hair, page 2 | 7 | 0 | 66 | 66 | 59 | 66 | 59 |
| Ants, page 3 | 7 | 1 | 41 | 39 | 35 | 41 | 32 |
| Eggs, page 2 | 6.5 | 4 | 58 | 43 | 39 | 40 | 16 |
| Bathroom, page 3 | 6.5 | 1 | 54 | 49 | 34 | 54 | 26 |
| Ants, page 1 | 5.5 | 1 | 43 | 38 | 34 | 43 | 28 |
| *Bathroom, written* | 3.5 | 5 | 48 | 29 | 36 | 40 | 11 |
| *Eggs, written* | 3 | 5 | 69 | 50 | 60 | 40 | 33 |
| *Hair, written* | 2.5 | 3 | 62 | 50 | 51 | 40 | 35 |
| *Water, written* | 2 | 8 | 38 | 15 | 28 | 38 | 0 |
| *Ants, written* | 2 | 1 | 64 | 59 | 57 | 64 | 51 |
| **Pairs of pages in order, of 12** | | | 7 | 6.5 | 8 | 5 | 7 |
| **Page above the written draft, of 15** | | | 7 | 9 | 6 | 9 | 9 |

**None of them works.** Taking points away or holding the score back puts two more pages above the written drafts, 9 of 15, but
pulls down the page both judges liked best, from 62 to 44 or 40. Its amounts match some
AI answers and contradict others in the same list. The wrong ants draft still beats all three ants pages under every one of them. With the
settled labels no option does better than 5.5 of 12 on the pages. So a contradiction is worth a clear warning, not a sum.

### The pairs in the wrong order

"Same order again" redraws the 16 facts at random, with repeats, 400 times, and counts how often the score gives the judges' order.
Near 50% means the pair hangs on which facts happened to be listed.

| The judges' better page | Score | Same order again | What went wrong |
|---|---|---|---|
| Eggs 1 over eggs 2 | 43 v 58 | 11% | **Fact list, and the score.** The gap is mostly Structure (7) and Citability (5) |
| Eggs 1 over eggs 3 | 43 v 65 | 10% | **Fact list.** 14 of the 22 points are Coverage |
| Hair 1 over hair 2 | 52 v 66 | 11% | **The score.** Hair 1 has no subheadings and loses 11 points in Structure. Coverage adds 8 |
| Hair 1 over hair 3 | 52 v 57 | 30% | **The score.** Coverage is level, and Structure takes 10. Also the closest call: each judge put one grade between them |
| Ants 3 over ants 1 | 41 v 43 | 53% | **A toss-up.** Two points apart, and either order comes out |

Four of the five involve just two pages, eggs 1 and hair 1. Both answer the question well and have a plain layout.

**The egg facts are a poor list for the question.** It asks how long. Only 4 of the 16 facts give a time. Ice water is there three
times, covering with water twice and bringing to the boil twice. Eggs 1 gives the times and little method, so the judges put it
first and the list gave it 38%. Facts are weighed by how often AI answers repeat them, not by whether they answer the question. The water list has the other
fault: it contradicts itself.

**How sure are the judges?** They put 12 of the 15 test pairs in the same order (80%), and 14 of 21 in practice (67%): 26 of 36
together (72%). The three test pairs they split on were left out, as planned. They agreed on all five pairs above, so none of the
five can be put down to a split. But most pairs are only a grade or so apart, and two judges agree half the time by luck.

### Each group alone

| On the 12 test pairs | Right | With the settled labels |
|---|---|---|
| Coverage | 8.5 (71%) | 6 (50%) |
| Citability | 6.5 (54%) | 6 (50%) |
| Structure | 5 (42%) | 5 (42%) |
| All three, 60/20/20 | 7 (58%) | 5 (42%) |

**Coverage alone did as well or better.** Structure did worse than guessing. But 1.5 pairs is a thin lead, and with the settled
labels Coverage is no better than guessing either. This does not show that Coverage works.

### What 12 pairs can and can't show

- **They can't tell a fair score from guessing.** Guessing gets 7 or more of 12 right 39% of the time.
- **They could have failed a good score.** One that is right 75% of the time reaches 9 of 12 only 65% of the time.
- **They are fewer than they look.** Three pairs on one keyword share pages and one fact list.
- **They can show** that nothing here supports showing the number, and that wrong advice can score well. One example is enough for
  the second.

**A fair next test: 30 new keywords, with 4 pages and 1 written draft with mistakes for each, 150 drafts.** That gives about 135
pairs of pages that both judges agree on. If the score is really right 75% of the time, the low end of the 95% range would then
be above 60% about nine times in ten. That was worked out by simulation, with judges who agree about as often as these do. Ten
keywords would manage it about half the time. Proving that Structure or Citability adds to Coverage would need more again.

**Cost: about US$3 to US$4.** Per keyword: a search (US$0.02), AI answers (US$0.03 as the app asks now, US$0.07 for the
longer list), five checks of the ticks (US$0.02) and paid page fetches where a plain one fails (up to US$0.02). The judges cost
nothing extra. The slow part is settling labels, and it can be skipped, as the test is of the score the app would show.

**Short lists matter more than this trial knew.** Decision 0043 now puts a brief at 11 facts on average, and some have 3 or fewer.
The minimum of 12 suggested above would hide the score on most briefs. Asking the engines more often gives longer lists.

## What this suggests

The maintainer decides. From this trial:

**One recommendation: build the facts list with warnings, and no score out of 100.**

- "9 of 16 facts covered", and what is missing, most repeated first. The ticks are the part that has been tested and passed
  ([spike 4](ai-match-spike-4.md)).
- Contradictions as "check this", with the AI answers' wording beside the draft's. Never "wrong", and never points off. On
  published pages half of these flags were false alarms, and wrong advice that no fact covers is never flagged. The screen must say so.
- Structure and Citability as tips, with no points.

If a number is still wanted, fix the fact list first: merge repeats, settle facts that contradict each other, and put facts that answer the question ahead of side
details. Then run the test above on new keywords. A better test again is which pages AI answers cite, compared with pages that rank
and are not cited.

### What was decided

The maintainer read this result and did not accept "no score". The product needs an AI score, so a simpler design will be tested
on new keywords and new drafts, with its own marks set first. That was decided after seeing this failure. Nothing on this page is
reinterpreted by it, and the new test will report page order against the same 75% mark as a second result.

## Limits

- Five test keywords are too few to settle it, and their scores under spike 4's older formula had been seen.
- Both judges are language models. A person has not graded these pages.
- The written drafts have no headings and are about 150 words.
- **The code differs from the written rules in small ways,** found in review and left as they were scored. A passage can sit in a
  heading or a table line. Specifics also uses the floor of half the facts. A share of subheadings is rounded up to a whole
  one. "Pointing back" also covers openings such as "But" and "So". A tied pair counts as half. Each was tested alone, and none
  changes the 7 of 12. Most move a draft's total by 3 points or
  fewer. The exception is taking passages only from paragraphs and list items, which drops water page 2 from 47 to 32.
- Months are not read as amounts, so "prune in June" earns nothing under Specifics.
- Facts came from an earlier mix of AI answers, not the sources now planned.
- Nothing was spent. Every page, search and tick came from the cache.
