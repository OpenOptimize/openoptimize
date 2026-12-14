# 0017: The outline is evidence, not part of the score

**Status:** accepted (2026-12-14)

## Context

A writer planning a piece wants to see how the ranking pages are laid out and
what searchers ask. The brief already read every page's subheadings to count
them, and already kept the questions from the search, but showed neither.
The open question was whether any of it should count toward the score.

## Decision

- Each read page's subheadings are kept on its entry in `competitors` as
  `headings`, a list of `{level, text}` in page order. Level is 2 or 3,
  matching what the extractor and the scorer already call a subheading. The
  page title is not included.
- The Outline view in the brief shows the search's questions, the
  subheadings worded as a question (ending in a question mark, each once,
  leaving out any the search already gave), and every read page's headings.
- **Nothing in the outline is scored.** Matching a draft's headings against
  other pages' headings would reward copying their structure, and it cannot
  be explained as simply as a term count. The structure checks already cover
  how many subheadings to use and whether they carry the brief's terms.
- A person who can write the draft can add any line to it as a subheading.
  It goes at the end of the draft, so nothing already written moves.
- Headings are shown as the pages wrote them. Nothing is filtered, merged or
  ranked, so there is no selection logic to explain or get wrong.
- Everyone who can see the brief sees the outline, share links included.

## Consequences

- `headings` is an optional, evidence-only field, so the brief schema stays
  at 1 and the builder and scorer versions do not change: the same pages
  give the same terms, ranges and score.
- A brief built earlier has no headings. Its Outline view shows the
  questions and says to rebuild from Pages for the rest.
- Picking out question headings is done in the frontend from the text
  alone. It is display, not scoring, and it has a test.
- Some headings will be noise (a newsletter prompt, a "related posts"
  block). Showing them is the cost of not filtering.
- If headings are ever scored, that is a scorer change with its own record.
