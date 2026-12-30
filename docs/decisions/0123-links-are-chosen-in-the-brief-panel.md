# 0123: Links are chosen in the brief panel, one at a time

**Status:** accepted (2026-12-31, issue #73). Follows [0083](0083-internal-link-suggestions.md), [0121](0121-closest-words-to-link.md) and
[0122](0122-link-targets-are-made-when-asked-for.md).

## Context

The scorer knows which of the site's pages a draft could link to, and where. A writer needs to see them beside the draft, judge each in its sentence, and link it.

## Decision

- **Links is a view in the brief panel**, opened by a button beside Compare. It says "not scored": a link never changes a score.
- **Pages are in three groups**: *Good matches* has the page's own words, *Check the fit* only a term the two share or part of the page's title, and *No words yet* may have wording to try ([0126](0126-words-to-try-writing.md)). Each says what it means.
- **Every link is added by a press, and there is no "Add all".** A match on words isn't a match on meaning, so someone reads each sentence.
- **A row stays where it was once its link is added**, with Undo in place of Add link, so the list doesn't move under the pointer. Each link is one step in the editor's own undo.
  Undo takes out only the link put in from that row. One the writer made to the same page stays. A link whose words were cut, and then pasted or
  brought back, counts as the writer's own: the row says Linked and has no Undo.
  So does one brought back with the editor's undo after the row's own Undo.
- **The draft is matched in the browser**, a moment after typing stops, with the same scorer the server runs. The pages come once, and again when the view is opened.
- **"In draft" lists every link to the site**, whoever added it and whether or not its page was read. A link to another website isn't listed.
- **Words are marked in the draft while a row is looked at.** The mark is part of the view and is never saved.
- **On a phone, choosing a sentence closes the panel** and shows the words. Opening the panel again returns to the same row.
- **A brief with no site has no button** until a site can be chosen there. Someone who can only read gets the same lists without the buttons.

## Consequences

- Up to 500 pages are checked. The view says so when a site has more that are related.
- A skip is saved at once, apart from the draft's text. One the server refuses is put back and said.
