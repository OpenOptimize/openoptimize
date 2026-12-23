# Trial: an AI search score in three groups

A test for #208. Nothing here is in the app. The maintainer chose three groups, **Coverage 60, Structure 20 and
Citability 20**, with weights a workspace can change as it can the content score's
([decision 0038](../decisions/0038-workspace-score-split.md)). The content score is not touched.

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
agrees with the judges on 11 of 14 pairs, the same as before them, and the correlation goes from 0.46 to 0.51. Against the
written drafts the fixes made things worse: 23 of 35 pairs, from 27.5.
