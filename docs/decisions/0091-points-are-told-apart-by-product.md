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
- **Two facts with a name are one point only for the same thing**: every word and number of one name is in the other,
  the rule the builder uses. What is said is then compared without the name. A fact with a name and one without are
  never one point.
- **When a remark is one word without its name, one shared word is enough** ("4K resolution", "resolution: 2K").
- **A keyword that asks for no amount needs one point many answers give, not two.** For such a keyword a point answers
  the question only because a third of the answers give it. Joining products had made more of those than there were, and
  told apart, a list of products can have only one. A keyword that asks for an amount still needs two.
- Facts with no name are joined as before. Builder version `0.19.0`, scorer version `0.9.0`.

## Consequences

- On four saved product keywords, points that mixed things went from 4 to 0 and points from 86 to 98. Eight of ten
  "how to" and other keywords did not change. The other two told apart kinds of paint and credit agencies.
- A brief built before 0.19.0 has no `about` and is scored as before until it is rebuilt.
