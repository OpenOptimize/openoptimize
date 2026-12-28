# 0103: The brief can be taken away as Markdown, instructions included

**Status:** accepted (2026-12-29). Changes [0030](0030-writers-brief-beside-the-draft.md) in one place.

## Context

Only the draft could be exported. The brief travelled as a share link alone, so
it could not go into a ticket, an email or another tool. 0030 said the writer's
instructions are never exported, so that they can't end up in a published page.
A copy of the brief without them would leave out what the writer was asked for.

## Decision

- **Copy brief** and **Download brief (.md)** are in the More menu, for
  everyone who can see the brief, share links included.
- It carries the instructions as they are on screen, unsaved words included,
  with the keyword, market, target keywords, terms and ranges, length,
  structure and keyword placement targets, the search's questions and what AI
  answers say.
- **It never carries the draft**, a score or the ranking pages' own text, and
  the draft's exports still never carry the instructions.
- **What a person set aside is left out**: terms and target keywords left out of
  the score, and AI facts marked Ignore. Both say "don't ask the writer for
  this".
- AI facts say how many answers said each, under a line that says they are not
  checked.
- Text from other sites and from AI answers is escaped, so it can't turn into
  Markdown or HTML. A "<" in the instructions is escaped too, because they can
  hold words taken from other sites.
- It is made in the browser from what the screen already has. The API does not
  give it.

## Consequences

- A web address in a question or a fact may still become a link where the
  Markdown is shown. The link reads as the address it goes to.
- A new part of a brief that a writer needs is added here as well.
