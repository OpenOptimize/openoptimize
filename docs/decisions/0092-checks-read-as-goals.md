# 0092: Every check reads as a goal, and readability has a grade

**Status:** accepted (2026-12-28)

## Context

In the brief panel some checks read as goals ("Sections of 300 words or fewer") and
some as headings ("Title and description"), though all had a dot. Readability had
one dot for two figures. "Brief" named the panel and "Writer's brief" named something
inside it.

## Decision

- **A check's name is a sentence that is true once it is met**, and its dot says
  whether it is: "The SEO title and meta description are the right length".
- **Readability is up to three goals**, each with its own dot: reading grade, average
  sentence length and share of long sentences. This replaces the two-sided range in
  [0048](0048-readability-guide.md) with its top end alone. A draft that is easier
  to read than the ranking pages has nothing to fix.
- **The grade is Flesch-Kincaid**, the formula most writers know. 0048 left it out
  because it needs syllables. They are counted by rule, the same way on the draft and
  the pages, so a miss falls on both. It is for English only, where the formula was
  fitted.
- **General goals stand in where a brief has no range**: grade 9, 20 words a sentence and
  25% long. They are judgement calls based on common plain-language advice, and the panel
  says they are general.
- **It is still never scored.**
- **"Writer's brief" is called "Instructions" on screen.** The code, the API and the
  export's file names keep the old name, so nothing that reads them breaks.
- **"Ignore" is called "Skip".** The API keeps `ignored`. What it does is unchanged
  ([0090](0090-ignoring-a-fact-keeps-the-score.md)): a skipped fact still counts.
- **An imported page's H1 is put back at the top** when the extractor leaves it out.
  A page can have several, so one that agrees with the page's `<title>` or `og:title` is
  taken first, and a logo, menu, hidden or footer H1 is not. When none is clearly the
  title, none is added: a wrong title is worse than a tip that one is missing.

## Consequences

Builder 0.20.0 and scorer 0.10.0. No score changes. Briefs need a rebuild to show the
ranking pages' grades.
