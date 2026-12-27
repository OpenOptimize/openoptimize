# 0074: The AI search score is 70 Coverage, 20 Answer up front, 10 Clear and quotable

**Status:** accepted by the maintainer (2026-12-26). Issue #208. Not built yet. Amends
[0039](0039-ai-search-readiness.md) (no number for AI search) and [0049](0049-fact-checklist.md) (no automatic
ticks, no score from the facts).

## Context

Writers want one number for AI search beside the content score. 0039 and 0049 said no for good reasons: rules
about form were not measured against real answers, and matching facts to a draft was not reliable enough.

[Trial 2](../methodology/ai-score-simple-core.md) has since tested a score built from the facts AI answers share. Following
its tips raised the score at 40 of 40 steps, and two blind AI judges said the draft got better each time. The trial left
what earns points to the maintainer, who wants the opening and the structure in the number, with less weight than the
facts, and wants each check to rest on a named source. Those are in
[the evidence for each check](../methodology/ai-score-evidence.md).

## Decision

**A separate score out of 100, beside the content score.** Neither reads the other, and the content score and its
split do not change.

| Part | Points | What it asks |
| --- | --- | --- |
| **Coverage** | 70 | Does the draft state the facts AI answers share for this keyword? |
| **Answer up front** | 20 | Does the opening answer the question? |
| **Clear and quotable** | 10 | Does the draft still make sense when a piece of it is lifted out? |

Workspace owners and admins can change the split, as they can for the content score
([0038](0038-workspace-score-split.md)). 70/20/10 is the default.

### Coverage, 70

- The facts are the brief's own ([0043](0043-ai-answer-facts.md)): at least two AI answers give each one. Facts that
  say the same thing count as one point, and covering any of them covers it. How facts are grouped, and which ones
  answer the question, follow "Points" and "Weight" in [trial 2](../methodology/ai-score-simple-core.md#the-score).
- A point that answers the question weighs 3 and any other weighs 1. Coverage is the weight covered over the weight of
  all points.
- **A small language model ticks each fact** covered, missing or contradicted. It never gives a number. The scorer
  works out the number from the saved ticks, so the same ticks always give the same score.
- The check **runs when the writer asks for it**, because each one costs money (about 0.7 US cents in the trial). After an
  edit, the app says the ticks are from an earlier version of the draft.
- The app uses one tested model, Gemini 3.5 Flash-Lite, asked as in [spike 4](../methodology/ai-match-spike-4.md). Each
  check records which model made it.
- The writer can overrule any tick, both ways. Their choice is saved apart from the model's label and beats it, and it
  survives a new check. A rebuild keeps it for a fact kept word for word, as in 0049. Facts ticked before this score
  existed count as the writer's "covered". A duplicate of a draft copies the writer's choices but not the model's labels,
  because it starts with no text. The scorer is given the points, the labels and the writer's choices, not the AI answers.
- A contradicted fact earns nothing and shows "check this". No points come off.
- When three or more facts of five words or more are pasted word for word from the list, none of the pasted ones
  count. Every other fact then needs a sentence of its own: one the model points at that is not from the list. The writer can still
  mark such a fact covered themselves.

### Answer up front, 20

Fixed rules read every sentence that starts in the first 100 words, headings left out. No model is used. The rules to
port are `openingByRule` in `packages/ai-match-spike/src/m6/cite.ts`.

- **10:** a line, not itself a question, holds the kind of answer the keyword asks for: a time for "how long", money for
  "cost", an instruction for "how to".
- **5:** a line gives something specific: that same kind of answer, or any amount.
- **5:** the first line passes either check above and is not a warm-up, such as "Welcome" or "In this guide".

### Clear and quotable, 10

Three fixed rules share the points equally. Each earns part marks up to its full-marks share. The rules to port are
`matching`, `sections` and `standsAlone` in `parts()` in the same file.

| Check | Counts | Full marks at |
| --- | --- | --- |
| **Headings say what the section covers** | H2 and H3 headings holding at least half of the keyword's main words, each word counted once and in any form | 33% of them |
| **Sections of 300 words or fewer** | Words in sections of that length, out of all words, including any before the first heading. A draft with fewer than two H2 or H3 headings gets none | 86% of words |
| **Sentences make sense on their own** | Sentences of 40 words or fewer that do not open by pointing back ("this", "they", "however") and are not questions. Sentences under four words are left out | 85% of sentences |

The full-marks shares are about the middle of the ranking pages in the first trials.

### Tips, with no points

Lists, steps and tables where they suit; very long paragraphs; vague claims; sentences holding several claims;
headings as questions; heading levels in order; and the SEO title and description lengths from 0039. "Answers first"
and "Sections" in 0039 are replaced by the scored checks.

### How it is shown

- The ranking pages' average sits beside the score, so a writer knows what is normal for the keyword. It is worked out
  once per brief, with the first check anyone asks for, from up to five pages (about 3 US cents). A page whose check
  fails is left out, and with fewer than three pages no average is shown.
- "Check this" warnings sit above the score. They are the only guard against wrong advice.
- A brief with fewer than 8 points, or fewer than 2 that answer the question, shows its list with no score. (Since
  [0091](0091-points-are-told-apart-by-product.md), 1 is enough for a question that asks for no amount.)
- The app calls Coverage "Facts covered" (renamed 2026-12-27), because the content score has a Coverage of its own that
  counts terms. The API keeps the name `coverage`. The app calls the last part "easier to read and quote". It never promises
  quality, ranking or being cited. It says "Microsoft recommends", not "AI search engines recommend", because
  Google's public advice differs.

### Where the code goes

The formula and every rule go in `packages/scorer`, in TypeScript. The scorer makes no model or network calls: it is
given the ticks. The editor, API and MCP all show its number. Building it bumps the scorer version.

## Before it ships

1. Close the hole in the paste guard: a pasted line must not earn a point through a similar fact that was not pasted. The
   trial's pasted drafts are the test, and none should gain more than about 6 points, down from 23. *Done in scorer 0.7.0:
   the most any gains is 5.4. A draft loses points when the model points at the pasted line rather than the writer's own.*
2. Drop chatbot offers ("If you tell me about the house…") from the facts. *Done in builder 0.16.0.*
3. Hide "check this" warnings that point at no sentence. *Done in scorer 0.7.0, along with those whose sentence has gone.*
4. Check the first real briefs. The trial used builder 0.12.0, and later builders make longer lists.

## Consequences

- Writers get one number they can act on, and every point traces to a fact or a rule.
- **The split is a judgement.** The trial tested 80/20 and 70/15/15. 70/20/10 was worked out afterwards on the same
  drafts. It matched the judges' order of the drafts as often as 80/20 with the opening checked by rule (78%), and rose at all 40 steps. That shows it does no
  harm, not that it is better.
- **The opening's 20 points are a choice.** Coverage alone ordered the drafts as well.
- **Form can earn points on a wrong draft.** With this split, mostly wrong drafts averaged 44 and off-topic ones 14,
  against 38 and 7 for 80/20. That is why the last part stays at 10.
- Coverage is only as current as the last check, unlike the other two parts, which update as the writer types.
- The opening and quotable rules use English word lists. Other languages need their own decision before they get a score.

## Considered

- **Coverage as the whole score.** Enough on the evidence alone. Not chosen, because the maintainer wants the opening and
  the structure to count.
- **A 60-word paragraph limit as a fourth quotable check.** Dropped to a tip: no source backs the number, and short
  paragraphs showed no link to being cited.
- **Points for lists, question headings, named sources or schema.** Left out: they do not suit every page, or sources
  disagree about them.
- **A language model grading the draft.** Rejected: nobody could explain the number.

## Left open

- Spotting vague headings such as "Learn more". The rule here only looks for the keyword's words.
- Letting a model connected over MCP tick the facts itself, in place of the paid check.
