# 0045: The readability guide: what a sentence is, and what a long one is

**Status:** accepted (2026-12-20)

## Context

Issue 71 asked to show how the draft reads beside the ranking pages: its
average sentence length and its share of long sentences, against the range on
the pages. The maintainer decided readability is shown as evidence first and
not scored; whether it is ever scored is a separate decision. Two things had
to be pinned down so the draft and the pages are measured alike: what counts
as a sentence, and what counts as a long one.

## Decision

- **Only paragraphs are read.** Headings, list items, table cells and code
  are left out. They are often fragments ("Rye flour"), and reading them as
  one- or two-word sentences would pull every average down by however many
  lists a page happens to have. Quotes are left out too: the editor keeps
  each paragraph of a quote apart, but the extractor reads a ranking page's
  quote as one block, so a quote could not be measured alike on both.
- **A sentence ends** at a line break (Unicode line and paragraph separators included), or at a run of `.`, `!`, `?` or `…`
  (with any closing quote or bracket kept with it, German „…“ and »…«, French « … » with its inner spaces, and corner brackets 「…」 included) followed by a space,
  unless the next word starts with a lower-case letter, looking past any
  quote, bracket, dash or space to its first letter. So `3.5`, `example.com`, `e.g. the` and
  `e.g. “rye flour”` do not split a sentence. Any space within a line counts,
  no-break ones included, since a browser and the extractor may each leave a
  different kind. A spaced ellipsis (`. . .`) is one mark. A full-width stop (`。！？`) ends one whatever follows it. The end of a block ends the last
  sentence. "Mr. Smith" still splits; a rule list of abbreviations would be
  English-only and never complete.
- **Words are counted as the word count counts them**, with the scorer's own
  tokeniser, leaving out sentence marks and double quotes (the tokeniser
  would keep a lone `…`, `。` or `«` as a word). Apostrophes stay, since
  they join a word. A piece with no words (a stray "...") is not a
  sentence.
- **A long sentence has more than 25 words.** Common plain-language guidance
  puts the warning between 20 and 25 words. At 20, ordinary web prose with a
  list of examples in it is flagged too often to be useful. Past 25, most
  readers need to go back over a sentence. It is one constant,
  `LONG_SENTENCE`, so a later decision can move it.
- **The pages' range is the middle half**: the first to the third quartile of
  the main keyword's pages, the rule the word guide uses. Like the word
  guide it carries no weight, so it can afford to leave a quarter of the pages
  outside at each end. Pages with no sentences are left out. With fewer than
  three pages left there is no range, as with the title and description
  lengths, and pages found for "also cover" keywords never stand in for
  them. The average is in whole words and the long share in whole percent,
  with halves rounded up in the builder as the browser rounds the draft's
  figures (Python's own rounding sends 12.5 to 12, the browser's to 13).
  Percentages are worked out from the counts, not the share, since
  100 × 0.575 is not quite 57.5 in floating point, and a quartile that
  lands a hair under a half still rounds up.
- **The scorer measures; nothing else does.** `reading()` in
  `packages/scorer` measures the draft, and the builder calls the same
  function through the scorer's `reading` operation for every ranking page.
  The builder only sets the range from those figures.
- **Never scored.** `Result` gains `reading`, measured alongside the score;
  nothing in the score reads it, and a brief's `reading` guide is read only
  by the panel. A test pins a fixed draft's score as it was under scorer
  0.5.0.
- **Older briefs show no range, not a wrong one.** A brief built before
  builder 0.9.0 has no `reading` guide. The panel shows the draft's own
  figures and says the range comes with a rebuild from Pages.
- **Versions.** Scorer 0.6.0 (a new field in its result), builder 0.9.0 (a new
  field in the brief). No schema bump: both fields are additions, as in
  [0016](0016-structure-ranges.md).

## Consequences

- The panel has a Readability line under AI search advice. Its Explain view
  gives both figures in plain words, each page's own figures, and how a
  sentence is counted.
- A draft that is mostly lists or tables can show "No sentences yet" while
  having plenty of words. That is honest: it has no running prose to measure.
- Sentence splitting is a rule, not a language model, and some cases are
  counted a little off, the same way on the draft and on the pages:
  an abbreviation or a quoted question before a capital or a number
  ("Mr. Smith", "Jan. 5", "“Coming?” Alice asked"), a
  sentence that opens in lower case ("iPhone", "’s Avonds"), a stop
  before a spaced ellipsis ("over. . . .Was", read as one four-dot
  ellipsis), and a symbol
  after a stop. A symbol such as `#`, `@` or `/` starts a new sentence, so
  "ready. @alice" splits, as it should, and so does "e.g. #sourdough": no
  rule on the next character gets both right. Languages that end sentences differently are
  counted a little off too.
- Scoring readability, grammar or style suggestions and reading-grade formulas
  are out of scope. Scoring it later would be a scorer change with its own
  record.

## Considered

- **Reading-grade formulas** (Flesch and the like). They need syllable counts,
  which are English-only and approximate, and the issue left them out.
- **Reading list items as sentences.** Rejected above: it measures how many
  lists a page has, not how its prose reads.
- **Splitting a page's quotes by paragraph in the extractor.** It would also
  change where a term can be counted across the paragraphs of a quote, a
  change to term counts well beyond this guide.
- **First quartile to second-highest page**, the scored ranges' rule. That
  rule is wide at the top so a scored check rarely fails a ranking page; an
  unscored guide is more useful showing where most pages sit.
