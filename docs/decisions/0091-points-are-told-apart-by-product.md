# 0091: AI search score points are told apart by product

**Status:** accepted (2026-12-27). Issue #427. Follows [0089](0089-facts-name-their-product.md) and amends
[0074](0074-ai-search-score.md): how facts become points, and when there are too few for a score.

## Context

Similar facts are one point, and covering any of them covers it. Decision 0089 put the product's name in each fact, and
the scorer then counted the name's words as words in common. "Acme Cam A1 Kit: pan and tilt" and "Acme Cam B2 Kit: 4G"
became one point. On one saved keyword, seven facts about three products were one point.

## Decision

- **The builder keeps the thing beside the fact**, as `about`. The scorer cannot tell a name from other words, and
  should not guess.
  A sentence that opens with the whole name in the heading above it ("Acme A1 has ...") keeps it too. A known side
  of the thing ("Acme Two, battery life") is not part of the name. Any other second heading stays: in "Drying times,
  Oil-based paint" the second is the thing, and two points that could be one are better than two products made one.
- **Two facts with a name are one point only for the same thing**: every word and number of one name is in the other,
  read as the builder reads them, so "paints" and "paint" are one. It must hold for every fact in the point: "Acme" can
  join "Acme A1" but never brings in "Acme B2". What is said is then compared without the name. A fact with a name and
  one without are never one point.
- **When a remark is one word without its name, one shared word is enough** ("4K resolution", "resolution: 2K").
  Two amounts with no word but the name ("Oil-based paint: 6 to 8 hours") are one point when the names are the same.
- **A keyword that asks for no amount needs one point many answers give, not two.** For such a keyword a point answers
  the question only because a third of the answers give it. Joining products had made more of those than there were, and
  told apart, a list of products can have only one. A keyword that asks for an amount still needs two.
- Facts with no name are joined as before. Builder version `0.19.0`, scorer version `0.9.0`.

## Consequences

- On four saved product keywords, points that mixed things went from 4 to 0 and points from 86 to 98. Eight of ten
  "how to" and other keywords did not change. The other two told apart kinds of paint and credit agencies.
- A brief built before 0.19.0 has no `about`, so its points stay as they were until it is rebuilt. The new minimum
  applies at once: a brief that had no score because only one point answered the question now gets one.
- A name shorter than its products ("Acme") goes with whichever comes first in the brief.
