# 0166: Groups, branded and anonymized queries in the public API

**Status:** accepted (2026-12-31). Builds on [0094](0094-search-console-figures-are-queried-freely.md), [0117](0117-search-console-answers-are-never-quietly-wrong.md) and
[0160](0160-filters-every-site-screen-shares.md) to [0165](0165-suggested-groups.md). Refs #437.

## Decision

- **Read only.** Groups and brand words are made in the app, where what a rule finds is shown before it is saved.
- **The app's own answers.** The API and the screens call the same functions, so they can't disagree.
- **`where` on the query address** takes the app's conditions, so one question can name a group, use the site's brand words, or join with "or". `filters` stays
  as it was. Only conditions on what a row is of go in it: figures have `limits`. It is refused with `property_id`, because groups are of the site.
- **Three reports**: `groups/figures`, `branded` and `anonymized-queries`. What a group holds, or a group over time, is a question with `where`.
- **Dates are never swapped.** The app shows the nearest dates it can. Someone reading JSON would not see that, so dates with no figures are refused, dates
  partly held are cut to those held with a note, and a comparison without all its days isn't made and says so.
- **`notes` in words, and null for unknown,** as in 0094. A field that isn't known is refused by name, in an address too.
- **Who can read what is as in the app.** Page groups are for anyone who sees the site. Keyword groups and every figure need a token of an owner or admin, and
  a list without keyword groups says they were left out.
- Suggested groups aren't in the API. They are for looking at before saving, and nothing can be saved there.
