# 0079: The brief panel: keywords above the terms, and tabs for Google's words

**Status:** accepted (2026-12-26). Replaces the switch in [0057](0057-target-keywords-apart-from-terms.md). The head of the panel was changed again by [0080](0080-two-scores-side-by-side.md).

## Context

Decision 0057 put the target keywords behind a **Keywords** choice in the
switch above the terms. A writer had to change the list to see the phrases the
page is written for. Google's language data (decision 0078) then added a second
thing to show: which terms Google also recognises, and what it says about them.
A third and fourth choice in one switch would not fit a 1366 × 768 window on
one line, and would mix two questions: which terms to show, and whether to
show only what is left to do.

## Decision

- **The panel reads top to bottom:** the score, a row of small buttons
  (Outline, Pages, AI answers, Readability, AI search advice), the target
  keywords, Do next, then the terms. The buttons replace the full-width rows.
  Each button's summary ("2 of 4 ticked") is in its tooltip and its accessible
  name. The Coverage, Usage and Structure figures left the score card: they
  are one press away under **Explain**.
- **Target keywords are always listed**, the main keyword first, each with the
  same count chip a term has. With one keyword the heading reads "Target
  keyword". They still do not appear among the terms and still count in the
  score as before. Opening one shows its own view: which search it came from,
  how many pages are listed under it, the term's figures and, for the main
  keyword, the scorer's keyword checks. Other terms that stand for the same
  keyword are reached from there.
- **Tabs choose which terms; a switch narrows them.** With Google's data the
  tabs are All, NLP and Other, each with its count. **To do only** is a
  separate switch that works on whichever tab is open and stays on when the
  tab changes. "N of M covered" counts every coverage term whatever is shown.
  A brief with no Google data has no tabs, only the switch.
- **NLP means "Google also recognises this term"**, not "Google chose it". A
  term in the NLP tab went through the same checks as any other.
- **A term's view** is titled "Term". It gives Used, Target, Pages and Weight,
  then what to do next and what it is worth, then Google's figures where there
  are any, then the ranking pages with uses and salience per page, then what
  makes up the weight. **Leave out** sits at the bottom.
- **"View all entities"**, on the NLP tab, lists every word Google recognised
  on two or more pages, and any term it recognised on one, sortable by name, pages or
  salience. A word that is not a term says why in a few words (everyday word,
  place name, a ranking site's name, repeats a term you have, on too few
  pages). It can be added as a term from its own view, which rebuilds the
  brief as adding any term does. Google's own ID for a word is not shown.
- **Views stack.** Back and Esc go one step: from a word to the entity list,
  then to the brief. Keyboard focus returns to the row each view was opened
  from, and each view opens at its top. A term you left out is listed as
  "Left out by you", and a target keyword opens as a target keyword.
- **Salience is a share of a page**, shown as a whole percent, "<1%" under one
  per cent and "–" where Google did not find the word. The figure for a term
  is the average over the pages read, as the builder saves it.
- **No matching in the frontend.** Which term a word belongs to, and why a
  word was left out, come from the brief as the builder saved them. The
  frontend reads Google's data through `frontend/src/lib/entities.ts` alone.

## Consequences

- The keywords take three or four lines of every brief. At 1366 × 768 with
  three keywords and the writer's brief folded, the first terms still show
  without scrolling, and a browser test holds that.
- The summaries of Outline, Pages and the rest are no longer readable at a
  glance; a failed rebuild keeps a visible mark on **Pages**.
- Nothing about scoring or term selection changes.
