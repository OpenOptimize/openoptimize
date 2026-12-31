# 0131: Showing what changed

## Context

History lets someone read an earlier version (0129), but not see how it differs from the draft or from the version before it. An unsaved copy (0130) is only useful beside the draft it lost to.

## Decision

- **Two comparisons.** "What it changed" compares a version with the draft kept before it. "Changed since" compares it with the draft now, as it is on screen, or as the server has it once someone else has saved.
  An unsaved copy has one, "What differs", with the draft as the older side, as it was written over it.
- **An unsaved copy is never the version before.** It was never the draft.
- **It is worked out in the browser** when asked for. Nothing is stored, and the server sends only the two versions.
- **Blocks first, then words.** Paragraphs, headings, list items and cells are matched in order, and an edited one shows only its changed words. A block sharing less than two fifths of its words with any near it is
  shown as taken out and put in. So is one that moved.
- **Never by colour alone.** What was added is underlined and what was removed is struck through. A block whose formatting, link, level or place in a list changed has a bar beside it, whether or not its words changed too. The marks use the
  colours the app has.
- **What was removed is drawn on the page and is no part of it.** A restore reads the version itself.
- **The title, description, slug, excerpt, images and ticked facts** that differ are listed above the text.

## Consequences

- Term marks are off here, as they would sit on top of the change marks.
- It isn't scoring: it counts words only to say how much changed, and nothing is stored or scored from it.
- A very large rewrite, past about 2,400 changed blocks, or 1,200 changed words in one block, on each side, shows as all removed and all added, so the page doesn't freeze.
- Which formatting changed isn't said, only that it did.
