# 0084: How the AI search score is shown, and which tips stay

**Status:** accepted (2026-12-26). Builds [0074](0074-ai-search-score.md) and [0077](0077-ai-check.md). Supersedes the
checks in [0039](0039-ai-search-readiness.md) and the checklist screen in [0049](0049-fact-checklist.md).

## Context

The brief panel had two rows about AI search: advice with no number, and a checklist of what AI answers say. The score
uses both, so showing three things side by side would leave a writer to work out how they relate.

## Decision

**One row, "AI search score", replaces both.** It opens one view: the score, any "check this" warnings, the three parts,
the facts, the two rule-based parts in full, then the tips.

- **Nothing is sent or spent by opening it.** Only the button starts a check. The view says what the next check costs
  whenever it is the first or also reads the ranking pages, and the view says what leaves the install.
- **The draft is saved before it is checked.** If it cannot be saved, no check starts. What is
  checked is the draft as saved, with anything typed while it was saving.
- **A check shows the draft's result as soon as it is in**, while the ranking pages are still being read.
- **After an edit the old ticks stay and the view says so.** The other two parts follow the draft as it is typed. The same
  notice shows when a rebuild adds a fact nobody has looked for.
- **A tick is the writer's word only where it differs from the check's.** Unticking what the check ticked records
  "missing", and ticking it again goes back to the check. Unticking what only the writer ticked does too.
- **No score says why**: not checked, too few facts, no facts, or not in English. With too few facts the list still shows,
  and no check is offered, because it could not give a score.
- **The split has its own form in Settings, Scoring.** It applies to every draft at once, unlike the content score's.
  A draft already open follows on its next check or reload.

**The tips.** They have no points and only open ones are listed.

| Tip | Open when |
| --- | --- |
| Lists or tables | There is neither |
| Short paragraphs | A paragraph is over 120 words |
| Facts, not vague claims | The draft uses one of a short list of phrases such as "cutting-edge" or "studies show" (English only) |
| Question headings | Under a quarter of the subheadings are questions |
| Headings in order | There are two titles, a subheading before the title, or an H3 before any H2 |
| Title and description | Either length is outside the brief's range |

120 words is a house number: Microsoft warns against "walls of text" and gives no figure.

**Left out:** 0074 also lists sentences that hold several claims. No fair rule for that was found, and Readability
already shows long sentences.

## Consequences

- "Answers first" and "Sections" are gone as advice. The score checks both.
- The scorer still calls the tips `readiness` in code and in its command line, so nothing that calls it breaks.
