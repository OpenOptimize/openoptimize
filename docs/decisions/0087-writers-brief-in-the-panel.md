# 0087: The writer's brief is a view in the brief panel

**Status:** accepted (2026-12-27). Changes where decision [0030](0030-writers-brief-beside-the-draft.md) shows it.

## Context

The writer's brief was a card above the scores, open until someone folded it.
On a laptop it took up to 45% of the panel and pushed **Do next** and the terms
off the screen. Folding it from the start would fix that, but a writer could
then miss the instructions altogether.

## Decision

- **It opens from a button and fills the panel**, like Outline and Pages. The
  button comes first in the row under the scores. Back or Esc returns to the
  scores.
- **It opens by itself once**, the first time a brief with instructions is shown
  in a browser. Where the brief panel is hidden, closed in a phone's drawer or
  showing Properties, that is when the panel is first shown. It does not take
  keyboard focus from the page.
- **A dot marks a change.** The browser keeps the revision it last showed. When
  the saved one differs, the button has a dot and says "Changed since you read
  it". Someone's own edits count as read.
- **It is remembered per browser, not per account.** Shared links have no
  account, and the rest of the screen's look is remembered the same way. A
  shared link is remembered by the first eight characters of its token, so the
  browser does not store the whole link.
- A pasted brief table moved into the writer's brief opens it.

## Consequences

- The scores, target keywords and Do next show without scrolling on a laptop.
- The instructions and the terms cannot be read at the same time.
- Someone who changes browser sees the instructions open by themselves again.
- What is stored, who can change it, and that it is never scored or exported
  all stay as 0030 has them.
