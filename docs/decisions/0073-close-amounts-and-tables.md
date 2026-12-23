# 0073: AI answers with close amounts back each other, and tables are read

**Status:** accepted (2026-12-23). Issue #366. Amends [0043](0043-ai-answer-facts.md) (how two claims are matched)
and [0067](0067-facts-that-stand-alone.md) (a table was not read). What is asked of the engines, how often, and that
a fact needs two answers all stay as they were.

## Context

Some briefs got only three or four facts, though the answers agreed on far more. Reading eight answers for each of the
two shortest lists showed why. Answers give the same price or time as slightly different ranges, and any difference in
a number kept two claims apart. The clearest amounts were in tables and headings, which were not read.

## Decision

- **Close amounts match.** Two claims that otherwise match may give different amounts when, for each kind of amount:
  - two ranges share at least half of what they cover together, and neither end is more than 1.5 times the other's
    ("$300 to $900" and "$350 to $900", but not "4 to 5" and "5 to 6"); or
  - one number is inside the other's range, and the range's top is at most twice its bottom ("45" and "40 to 50"); or
  - one is a bound on the same number ("5" and "at least 5").
- **What never matches on a close amount:**
  - a number with no unit, which is a place on a scale ("661 to 734 is good"), and a choice ("2 or 4 weeks");
  - two claims that each name a case and not the same one: inside and outside, single and double storey, small and
    large, soft and hard, and so on, from a fixed list;
  - two amounts from one answer, which means two things by them.
- **Only the other words count** towards two claims with different amounts matching. The numbers and their units do not.
- **The fact shows an amount an answer gave**, never one worked out from several. One number backs a range it fits, and
  a range does not back one number, so "30 to 60 minutes" is shown over "1 hour". The claim with the most backing is
  shown, then the one whose exact amounts most answers give.
- **A table's amounts are claims.** A row reads as its first cell and the amount: "Small potatoes: 35 minutes". A table
  with more than two columns names the column too. A two-column table with the amount first is turned round. Cells
  without an amount are left out, as they seldom read alone. So are tables introduced as an example, whose numbers are
  made up.
- **So is an amount in a heading.** "35 minutes – Small potatoes" reads "Small potatoes: 35 minutes". A short line
  under such a heading only describes it, so it can back a fact but is never one.
- **The same amount is shown once.** A fact that gives a better-backed one again, with the same or a close amount, is
  left out. The answers behind it are not added to the other's count.
- Builder version `0.13.0`.

## What it changed

Ten Australian keywords, with the same saved answers before and after. Each figure is an average over eight picks of
the answers.

| Asks of each website | Facts a brief, before | After | Shortest list, before | After | Cost of the answers |
| --- | --- | --- | --- | --- | --- |
| 3 (today) | 11.0 | 12.5 | 1.5 | 5.5 | US$0.028 |
| 6 | 24.4 | 26.9 | 8.4 | 13.2 | US$0.052 |

Read by hand, over three of those picks:

- 82 different pairs of claims now back each other on a close amount. None was clearly wrong, and two were doubtful.
- About 35 of 42 new facts were useful at 3 asks, and about 47 of 53 at 6. The rest were mostly sums from a worked
  example told in prose ("a loss of $10,000").

## Consequences

- The gain is where it was needed, in prices and times. Keywords about advice hardly change.
- The number of answers beside a fact now means "said this or something close to it".
- Known limits:
  - Two ranges for one thing that are not close ("$6,000 to $10,000" and "$7,000 to $14,000") are both shown when each
    has two answers.
  - The list of cases is fixed and in English. Two cases it does not know, with close amounts and otherwise the same
    words, can be joined.
  - Months and other dates are not amounts, so a table of planting months is still not read.
  - A worked example is only spotted by words such as "example" just before its table.
  - Each claim is still compared with the first one in its group, so the order of the answers matters a little. The
    order is fixed, so a brief never changes by itself.

## Considered

- **Matching claims in other words** ("shake the tray" and "turn the potatoes"). Measured, not built. Of 40 pairs that
  share slightly too few words today, about 16 said the same thing, so a looser match would join more wrong pairs than
  right ones. A list of synonyms would have to cover every topic, and a language model is ruled out (0043).
- **Showing the widest or the average range.** Rejected: no answer would have said it.
