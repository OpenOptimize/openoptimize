# 0019: Showing the brief's terms in the draft

**Status:** accepted (2026-12-15)

## Context

A writer could see how often a term was used, but not where. Marking the
terms in the draft shows what is covered and where a term is over-used.

## Decision

- **The scorer says where a term is; the editor only draws it.** `locate` in
  `packages/scorer` reads the document and matches exactly as `score` does and
  returns each use as a path to a text node and the characters within it.
  Nothing in the frontend decides what matches, so the marks and the counts
  cannot disagree. Counting and locating share one matching loop.
- **Marks are editor decorations.** They are never part of the saved draft, an
  export or a copy.
- **A mark is an underline in the term's state colour** (in range, below, or
  above), using the existing tokens. The writer's own highlighter is a fill, so
  the two read apart even though both can be yellow.
- **Off by default, remembered per browser,** with the light or dark choices.
- **Opening a term in the brief panel shows that term's uses** whether or not
  all terms are shown: they are filled in, the first is scrolled to, and two
  buttons step through them. Leaving the term clears the marks.
- **Typing moves existing marks with the text at once.** The terms are looked
  for again 150 ms after typing stops, so a keystroke never waits on a search
  of the whole draft. On a 3,000-word draft with 60 terms the search took
  under 3 ms on a laptop; the pause is a margin for slower machines.

## Consequences

- A use split by formatting, or across the paragraphs of one table cell, is
  drawn as one mark from its first word to its last.
- Where two terms overlap ("sourdough" inside "sourdough starter") both are
  marked, and the overlap takes the colour of one of them.
- If a character cannot be mapped back to the text as written, that block's
  uses go unmarked rather than being drawn in the wrong place. They are still
  counted.
