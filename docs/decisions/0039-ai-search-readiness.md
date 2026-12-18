# 0039: AI search readiness, a rule-based second dial

**Status:** accepted (2026-12-18). The first half of issue #36; the half that
needs a language model stays there.

## Context

Answer engines quote pages. Some drafts are easier to quote than others: one
that opens with a plain answer, splits into clear sections and lays steps out
as a list gives an engine a clean piece to lift. Writers asked for a signal for
this beside the content score.

The content score must not move to make room for it. Teams have set their own
splits (decision 0038) and a writer's score must not jump under them. And the
signal must keep the scorer's promises: the same draft always gets the same
result, in the browser and on the server, and every number is explained.

So five things needed settling: where it lives, which checks, their weights,
their thresholds, and how it is shown.

## Decision

- **A separate result from the same package.** `readiness(brief, blocks, meta,
  tables)` in `packages/scorer` returns `{ scorer, score, checks }`. It reads
  nothing from `score()` and `score()` reads nothing from it, so the content
  score, its parts and the workspace split are exactly as they were. The
  browser runs it in the scoring worker beside `score()`; the server runs the
  `readiness` op of the scorer's command line. No rule is written in Python or
  in the frontend.
- **Pass or fail checks with fixed weights that add up to 100.** The dial is
  the sum of the weights of the checks that pass. Each check reports what it
  asks (`about`), what it found, the fix when it fails and the points still on
  offer (`gain`). Partial credit inside a check was left out: a check that
  passes or fails is easier to explain and to act on.

| Check | Points | Passes when | Why this weight |
| --- | ---: | --- | --- |
| **Answers first** | 30 | The first block after the first H1 (from the top when there is no H1; only images and blank blocks skipped, so a second H1 there fails) is a paragraph of 10 to 60 words, with no subheading anywhere before it, even above the H1, and, in English, does not open with a word that leans on earlier text (this, that, these, those, it, its, they, their, them, here, above, below, but, and, so, also, however). The first word is read past any opening quotation mark or bracket. Text above the H1 is not an opening. | The strongest single signal: answer engines most often quote a short, self-contained answer near the top of a page. |
| **Sections** | 25 | At least 2 H2 sections, each with some text (a paragraph, list item, quote, table or code) before the next H2 or H1. Text under an H3 inside it counts. | Sections let an engine lift one part without the rest. An empty section is a heading with nothing to quote. |
| **Question headings** | 15 | A quarter of all subheadings, rounded up and at least one, are questions. Subheadings are H2 to H6: the editor reads H4 to H6 as H3, as every structure check does. A question ends with a question mark ("?", the full-width "？" or the Arabic "؟", before any closing quote, bracket or space, in any quoting convention: „…?“, « … ? », 「…？」, ＂…？＂) or starts with "¿" in any language, or, in English, starts with a question word (how, what, why, when, where, which, who, can, do, does, is, are, should and so on) after any opening punctuation. | Headings worded as people ask point straight at an answer. A quarter, not all: a page of only questions reads badly. |
| **Lists or tables** | 15 | The draft has at least one list item with text, or one table. The explanation says a list is there rather than counting items, since a list item with two paragraphs reads as two blocks. | Steps, options and comparisons laid out this way are lifted whole. One is enough to show the habit; more is not rewarded. |
| **Title and description** | 15 | The SEO title and meta description are both inside the lengths the brief already uses (its own ranges from the search results, or the general guides of 30 to 60 and 120 to 160 characters). | Engines read both to decide what a page is about. Reusing the brief's lengths means one target per field, not two. |

- **Thresholds.** 60 words is the upper end of the answer length that
  answer boxes tend to show; below 10 words an opening is rarely a full answer.
  Words are counted the way the scorer counts them everywhere (a hyphenated
  word is two). The thresholds and weights are exported
  (`ANSWER_WORDS`, `MIN_SECTIONS`, `QUESTION_SHARE`, `READINESS_WEIGHTS`) so
  the app and anyone using the package read the same numbers.
- **Blank blocks are no blocks.** `readiness()` drops blocks with no text
  (images aside) before it reads, as `blocksFromDoc` does, so blocks passed in
  directly score the same as the document they came from.
- **Word lists only for English.** The leaning words and question words are
  English. For a brief in another language only the question mark counts as a
  question, and no opening word fails "Answers first".
- **Tables and lists come from the document.** A table cell and a code block
  are both `other` blocks, so `blocksFromDoc` cannot tell them apart, and a
  list item holding only a quote reads as a `quote` block. `tablesInDoc(doc)`
  and `listsInDoc(doc)` count tables and list items with text in the editor
  document and are passed in. The block type was
  not changed, because the brief builder and the public API share it.
- **Shown beside the score, never in it.** The editor's score panel has a row
  under the score with a small dial, the number and how many of the five checks pass;
  clicking it opens the working for each check. The dial is green from 80,
  yellow from 50 and orange below. The Scoring screen lists the checks and
  their points and shows the dial for the worked example. Changing the split
  there never moves it. It does not appear in "Do next", which stays about
  the content score.
- **Versions.** Scorer 0.5.0. A new result is a minor bump; no content score
  changes. No brief schema change: the checks read the draft and the brief's
  existing length checks only.

## Consequences

- Writers get a second, separate target with every point explained, and the
  content score means exactly what it did.
- The checks judge form, not meaning. A draft can pass all five and still
  answer the wrong question. The checks that need meaning (which questions
  are answered, which facts are covered, whether a paragraph can be quoted
  alone) need a language model and stay in #36, with their own record.
- The readiness result is not saved with a draft yet, and the Google Docs
  sidebar and public API do not show it. Each can follow in its own issue
  by calling the same function.

## Considered

- **Blending it into the content score as a fourth part.** Rejected: it would
  move every existing score and every workspace split.
- **Partial credit within checks.** Rejected for now: harder to explain, and
  each check is already small.
- **Heading questions read from the brief's searched questions.** Left out:
  matching meaning is the language-model half.
