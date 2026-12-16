# 0029: The SEO title and meta description are written and scored

**Status:** accepted (2026-12-16). Updates 0009 and the title weight in 0016.

## Context

A draft's title was its first heading. There was nowhere to write the page's
SEO title (the `<title>` tag) or its meta description, which writers are
usually asked to supply. Issue 70 asked whether they should be plain fields or
carry checks in the score. The maintainer decided they are scored, worth about
15 points of 100 together. Today the title (the draft's first heading) is
worth 5.

Three things had to be settled: where the 15 points come from, how a length
range is set, and how briefs built earlier keep their scores.

## Decision

- **Two fields above the draft**: SEO title and meta description. They are
  saved with the draft (`Draft.seo_title`, `Draft.description`) and sent with
  it to the scorer. A save that leaves them out keeps them as they are.
- **Four new check kinds**: `keyword_in_seo_title`, `seo_title_length`,
  `keyword_in_description` and `description_length`. A keyword check passes
  when every content word of the keyword is in the field, as for the draft's
  title. A length check passes when the length is inside the range, both ends
  included. An empty field fails its checks: the first heading is not used in
  its place, because what is published is the field.
- **The fields are not the draft's text.** No term is counted in them and no
  other check reads them, so they cannot be stuffed for coverage.
- **Length is counted in characters** by the scorer: outer space dropped, a
  run of space counted once, each character once however it is stored
  (accents composed to NFC first). The builder measures the ranking pages
  with the same function.
- **Ranges come from the search results.** For the main keyword's pages that
  were read, the title and description the results showed. The range runs
  from the first quartile to the second-highest, the rule used for every other
  range (0016). With fewer than three to go by (a brief read from addresses,
  or results without descriptions), the general guides: 30 to 60 characters
  for a title, 120 to 160 for a description. They are about what a result
  shows before it is cut short, and the brief marks them `general`. Only the
  main keyword's results count, never an "also cover" keyword's. A rebuild
  that keeps a page from deeper in the results takes its title and
  description from the cached deeper search, without searching again. Each
  page keeps its description in the brief as evidence, and is scored with its
  title and description, so the ranking pages' scores include these checks.
- **Structure becomes a quarter of the score.** New briefs use 65/10/25
  (coverage, usage, structure) instead of 70/20/10, as the maintainer chose.
  Coverage gives up 5 points and usage 10: coverage is what a brief is for,
  and usage partly repeats it, since a term in its range is also covered.
- **Check weights are points at the default split**, so the 25 structure
  points read straight off the brief:

  | Check | Weight (points) |
  | --- | --- |
  | Keyword in the title (first heading) | 5 |
  | The other checks on the draft (opening, subheadings, terms in subheadings, paragraphs, images) | 5 shared: 1 each, or 1.25 each when images are not checked |
  | Keyword in the SEO title | 6 |
  | SEO title length | 3 |
  | Keyword in the meta description | 3 |
  | Meta description length | 3 |
  | **Total** | **25** |

  The draft's own checks are worth the 10 points they were. The four new
  checks are worth 15. The keyword in the SEO title counts most of them: it is
  the strongest placement, and the one a result shows in bold.
- **The editor shows a guide beside each field**: the length and the range,
  coloured like a term (short, in range, over). A brief built before these
  checks shows the general guides, marked as not scored.
- **Exports carry them.** Markdown gets front matter (`title`,
  `description`). The HTML download becomes a whole page with a `<title>` and
  a `<meta name="description">`. The Word file sets its title and description
  properties. Copying the draft copies the draft alone.
- **Older briefs are untouched.** They carry their own checks and weights, and
  the scorer reads the fields only for the new checks. The same brief and
  draft give the same score as under scorer 0.3.2, whatever is in the fields.
- **Versions.** Scorer 0.4.0, builder 0.6.0. No schema bump: the check kinds
  and `Competitor.description` are additions.

## Consequences

- A new brief's maximum without the fields is 85. A writer who fills them in
  well gains 15 points, more than any one term.
- The default split moves for new briefs only. Two briefs for the same
  keyword built before and after this change give different scores for the
  same draft; the builder version marks it. The Scoring screen's worked
  example starts from 65/10/25.
- Coverage is worth 5 points less in a new brief, and usage 10. A draft strong on terms and
  weak on its title and description scores lower than it did.
- The Google Docs add-on scores the draft without the fields, so for a new
  brief it shows the four checks as failing. Bringing the fields into the
  add-on is a follow-up.
- Search results that rewrite or cut a title shape the range like any other.

## Considered

- **Plain fields with no score.** Rejected by the maintainer: writers are
  asked to supply them, and the score is the list of what is left to do.
- **Keeping 70/20/10 and fitting the fields into the tenth.** The draft's own
  checks would drop to 4 points between them, and the fields to 6.
- **60/15/25**, keeping coverage and usage near their old ratio. Rejected by
  the maintainer in favour of 65/10/25, which takes less from coverage.
- **A separate title score.** Rejected in 0009 for the same reason: more to
  explain for little gain.
- **Falling back to the first heading for an empty SEO title.** Many systems
  do, but the score would then pass a check for a field nobody wrote.
- **Counting terms in the fields.** It would let a writer earn coverage by
  listing terms in a description.
- **Measuring length in pixels**, as a result is cut. It depends on a font and
  a renderer, which the score cannot.
