# 0080: The two scores side by side

**Status:** accepted (2026-12-26)

## Context

The AI search score (decisions 0074, 0077 and 0084) first appeared as a row
under the content score, with a smaller number. The new panel layout (decision
0079) had turned the rows under the score into small buttons, among them
**AI answers** and **AI search advice**, which the AI search score replaces.
Left as a row, the second score read as one more link rather than a score, and
its working showed points differently from the content score's.

## Decision

- **Both scores head the panel, side by side, as two cards of the same size.**
  Each has its name, its number out of 100, one line on where it stands and a
  bar. The content score's line is the distance to its target; the AI search
  score's is what to do next ("Not checked yet", "3 suggestions", "Needs a new
  check"). Each card opens its own working. A brief with no facts from AI
  answers keeps both cards: its AI search card has no number and says so, and
  still opens the tips. "Needs a new check" shows only to someone who can run
  one.
- **The cards replace the "Explain" label** with an arrow, since there is no
  room for it twice. The views are titled **Content score** and **AI search
  score**.
- **AI answers and AI search advice are no longer buttons.** The facts and the
  tips are inside the AI search score. Outline, Pages and Readability remain.
- **Both workings show a part as points out of its share**, such as "14 of 70"
  for the AI search score and "0.8 of 65" for the content score. The content
  score used to show the sum ("0.65 × 1% = 0.8"); the share covered is now in
  the line under each bar.
- Settings and How scores work say "open its content score" where they said
  "its score's Explain panel".

## Consequences

- Someone opening a draft sees both numbers and, for each, the next thing to
  do, without scrolling.
- At 360 pixels wide each card is about 160 pixels; the names and lines fit,
  and a browser test holds that.
- Nothing about either score's rules changes.
