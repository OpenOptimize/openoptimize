# 0039: AI search advice, rule-based checks with no number

**Status:** accepted (2026-12-18), amended 2026-12-19: advice only, no number
(see "Why no number" below). Issue #185, reworked in #205.
Amended by [0074](0074-ai-search-score.md) (2026-12-26): AI search has a number of its own.
Its checks are superseded by [0078](0078-ai-score-screen.md).

## Context

Answer engines quote pages. Some drafts are easier to quote than others: one
that opens with a plain answer, splits into clear sections and lays steps out
as a list gives an engine a clean piece to lift. Writers asked for a signal for
this beside the content score.

The first version of this record gave the checks fixed weights and showed a
0 to 100 dial. Before it shipped, the maintainer settled how OpenOptimize will
judge a draft for AI search: by how much of what real AI answers say for the
keyword it covers, sampled when the brief is built and checked with small
local models (#203 to #207). A rule-based number beside that would read as a
second AI score built on guesses, so the checks became advice.

The content score must not move to make room for it. Teams have set their own
splits (decision 0038) and a writer's score must not jump under them. And the
signal must keep the scorer's promises: the same draft always gets the same
result, in the browser and on the server, and every number is explained.

So four things needed settling: where it lives, which checks, their
thresholds, and how it is shown.

## Decision

- **A separate result from the same package.** `readiness(brief, blocks, meta,
  tables, lists)` in `packages/scorer` returns `{ scorer, checks }`. It reads
  nothing from `score()` and `score()` reads nothing from it, so the content
  score, its parts and the workspace split are exactly as they were. The
  browser runs it in the scoring worker beside `score()`; the server runs the
  `readiness` op of the scorer's command line. No rule is written in Python or
  in the frontend.
- **Pass or fail checks, no number.** Each check reports what it asks
  (`about`), what it found, whether it passes and the fix when it fails.
  Partial credit was left out: a check that passes or fails is easier to
  explain and to act on.

| Check | Passes when | Why it matters |
| --- | --- | --- |
| **Answers first** | The first block after the first H1 (from the top when there is no H1; only images and blank blocks skipped, so a second H1 there fails) is a paragraph of 10 to 60 words, with no subheading anywhere before it, even above the H1, and, in English, does not open with a word that leans on earlier text (this, that, these, those, it, its, they, their, them, here, above, below, but, and, so, also, however). The first word is read past any opening quotation mark or bracket. Text above the H1 is not an opening. | The strongest single signal: answer engines most often quote a short, self-contained answer near the top of a page. |
| **Sections** | At least 2 H2 sections, each with some text (a paragraph, list item, quote, table or code) before the next H2 or H1. Text under an H3 inside it counts. | Sections let an engine lift one part without the rest. An empty section is a heading with nothing to quote. |
| **Question headings** | A quarter of all subheadings, rounded up and at least one, are questions. Subheadings are H2 to H6: the editor reads H4 to H6 as H3, as every structure check does. A question ends with a question mark ("?", the full-width "？" or the Arabic "؟", before any closing quote, bracket or space, in any quoting convention: „…?“, « … ? », 「…？」, ＂…？＂, ❝…？❞) or starts with "¿" in any language, or, in English, starts with a question word (how, what, why, when, where, which, who, can, do, does, is, are, should and so on) after any opening punctuation. | Headings worded as people ask point straight at an answer. A quarter, not all: a page of only questions reads badly. |
| **Lists or tables** | The draft has at least one list item with text, or one table. The explanation says a list is there rather than counting items, since a list item with two paragraphs reads as two blocks. | Steps, options and comparisons laid out this way are lifted whole. One is enough to show the habit; more is not rewarded. |
| **Title and description** | The SEO title and meta description are both inside the lengths the brief already uses (its own ranges from the search results, or the general guides of 30 to 60 and 120 to 160 characters). | Engines read both to decide what a page is about. Reusing the brief's lengths means one target per field, not two. |

- **Thresholds.** 60 words is the upper end of the answer length that
  answer boxes tend to show; below 10 words an opening is rarely a full answer.
  Words are counted the way the scorer counts them everywhere (a hyphenated
  word is two). The thresholds are exported
  (`ANSWER_WORDS`, `MIN_SECTIONS`, `QUESTION_SHARE`) so
  the app and anyone using the package read the same numbers.
- **Blank blocks are no blocks.** `readiness()` drops blocks with no text
  (images aside) before it reads, as `blocksFromDoc` does, so blocks passed in
  directly get the same advice as the document they came from.
- **Word lists only for English.** The leaning words and question words are
  English. For a brief in another language only the question mark counts as a
  question, and no opening word fails "Answers first".
- **Tables and lists come from the document.** A table cell and a code block
  are both `other` blocks, so `blocksFromDoc` cannot tell them apart, and a
  list item holding only a quote reads as a `quote` block. `tablesInDoc(doc)`
  and `listsInDoc(doc)` count tables and list items with text in the editor
  document and are passed in; `readinessFromDoc(brief, doc, meta)` does all of
  this in one call, and the editor, the Scoring screen and the server all use it
  so they read a document the same way. The block type was
  not changed, because the brief builder and the public API share it.
- **Shown beside the score, never in it.** The editor's score panel has an
  "AI search advice" row under the score saying how many suggestions are open;
  clicking it opens what each check found and its fix. The Scoring screen
  lists the checks and shows which pass for the worked example. Changing the
  split there never moves them. They do not appear in "Do next", which stays
  about the content score.
- **No content type rules yet.** Briefs have no content type, so the checks
  are the same for every draft. Advice that depends on the kind of page can
  follow once briefs record one.
- **Versions.** Scorer 0.5.0. A new result is a minor bump; no content score
  changes. No brief schema change: the checks read the draft and the brief's
  existing length checks only.

## Consequences

- Writers get plain advice with every check explained, and the content score
  means exactly what it did.
- The checks judge form, not meaning. A draft can pass all five and still
  answer the wrong question. Which facts a draft covers is the job of the
  AI fact list (#203 to #207), with its own record.
- The advice is not saved with a draft yet, and the Google Docs
  sidebar and public API do not show it. Each can follow in its own issue
  by calling the same function.

## Why no number

- A score suggests the checks predict whether AI answers quote the page. They
  do not: they are reasonable habits, not measured against real answers.
- The AI score OpenOptimize will show is coverage of facts from real AI
  answers. Two numbers about AI search would compete, and the rule-based one
  would be the weaker.
- Fixed weights invite writers to chase points on form (adding a question
  heading for 15 points) rather than to answer well.

## Considered

- **Keeping the 0 to 100 dial.** Rejected for the reasons above.
- **Blending it into the content score as a fourth part.** Rejected: it would
  move every existing score and every workspace split.
- **Partial credit within checks.** Rejected: harder to explain, and each
  check is already small.
- **Heading questions read from the brief's searched questions.** Left out:
  matching meaning is the language-model half.
