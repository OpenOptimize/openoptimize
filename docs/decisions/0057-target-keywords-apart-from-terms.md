# 0057: Target keywords listed apart from the terms

**Status:** accepted (2026-12-21). The switch and where the keywords are listed were replaced by [0079](0079-brief-panel-layout.md).

## Context

A brief's main keyword and its "also cover" keywords (decision 0011) were
shown as ordinary chips among the terms. The builder keeps each one as a term
so the phrase is always asked for, but nothing marked them as the keywords the
page targets rather than terms picked from the ranking pages. On a brief with
several keywords they were hard to find and easy to mistake for coverage terms.

## Decision

- **A Keywords choice joins the switch above the term list**, which now reads
  Keywords, Terms and To do (Terms was "All terms"). Its accessible name is
  "Target keywords", and the list it shows starts with that label. Terms stays
  the default, so the panel opens as it did. A second switch was tried, but
  the bar then wrapped to two lines and left a 1366 × 768 window no room for
  the terms; one switch keeps the bar to one line.
- **Target keywords lists the main keyword, then each "also cover" keyword.**
  Each shows its uses against its range as the same chip a term has, and how
  many pages are listed under it. The main keyword also shows the scorer's
  keyword checks (title, first 100 words, SEO title, meta description), and the
  tab says which country was searched. Opening a chip opens "Why this term".
- **The Terms tab lists the coverage terms alone.** A term that stands for a
  target keyword moves to the keywords tab, and "covered" counts the terms
  shown. The keywords still count in the score exactly as before: this only
  changes where they are listed.
- **No matching of our own.** The term for a keyword is found by the scorer's
  key, the way an added text is (`addedIn`). Counts, ranges, status and check
  results all come from the scorer's result.
- **A keyword with no count says why.** Since builder 0.7.0 every keyword is
  kept as a term, so a keyword has no term only on an older brief or when
  someone left it out. The list says which, and what gets a count back: a
  rebuild (changing pages or adding a term), or using it again from Left out.
  The controls are named only to someone who can use them. For the main
  keyword it adds that its checks still apply, without naming the words: the
  checks can fall back from `keywordTokens` to the keyword's own words. A term
  still in the brief wins over a left-out one the scorer counts the same.
- **Pages are counted as the brief lists them.** A page is listed once, under
  the first keyword that found it (decision 0011), so an "also cover" keyword
  says how many pages its search added. With "also cover" keywords the main
  keyword says only how many pages are listed under it, because a page kept
  through a rebuild is filed under it whichever search found it. A keyword
  with no words the scorer counts (such as "$") matches only a term with its
  own text.
- **Focus follows the panel.** Opening a keyword or term moves focus to Back;
  going back returns it to what opened the view, unless focus has moved out
  of the panel meanwhile.
- **No schema, builder or scorer change.** Older briefs without `also` show the
  main keyword alone.

## Consequences

- A writer can see at a glance what the page targets and how each keyword is
  doing, apart from the coverage terms.
- The Terms tab's "covered" count no longer matches the number of terms in the
  brief when a keyword is a term. Every term still has a chip: a keyword's
  terms (two, in an older brief that kept a singular and a plural) sit under
  Keywords, the rest under Terms.
- A keyword whose term was left out shows as left out, and is put back from the
  Left out list in the Terms tab as before.
