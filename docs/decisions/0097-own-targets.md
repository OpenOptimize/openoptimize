# 0097: Your own targets sit in the brief, beside what the ranking pages gave

**Status:** accepted (2026-12-29). Builds on [0016](0016-structure-ranges.md).

## Context

A brief's ranges come from the ranking pages. Sometimes the page being written has a
reason to differ: a short landing page, a house style with fewer headings, a word
count someone has already agreed. Until now the only answers were to ignore a failed
check or leave the score short.

A score against ranges someone chose does not compare with the ranking pages' scores,
so a changed target has to be marked wherever it shows, and undone exactly.

## Decision

- **A person can set a word goal, and a range for headings, paragraphs and images.**
  Anyone who can change the brief can. Term ranges and weights are not theirs to set.
- **The change is made in the brief's own data**, where the scorer already looks. The
  check takes the person's `min` and `max`, and what the ranking pages gave is kept
  beside them as `original`. No scoring code changes, and a brief nobody changed holds
  nothing new and scores exactly as it did. There is no second copy on the brief's
  row to drift from it, and copying, exporting, sharing or loading a brief takes its
  targets along.
- **Every change starts from the ranking pages' own checks**, never from the last
  change, so the original survives any number of them.
- **The word goal is `words.goal`**, beside the pages' figures. It stays a guide and
  never moves the score.
- **A check the builder left out can be asked for.** When the ranking pages have no
  images there is no image check. Setting a range adds one, with `original` as null to
  say the pages gave none. It counts as much as each other check on the draft's
  body, and the others keep their weights. Going back to the ranking pages takes it
  out again. A brief from before those counts were checked works the same way. One that
  asked only for a least number of subheadings keeps that as its original.
- **The ranking pages' scores stay against their own ranges**, before and after a
  rebuild. They say how those pages do by what they have in common, and a goal
  set for one draft has nothing to say about them. The score view says so when a range
  is changed.
- **A rebuild keeps the targets** and takes the new originals from the new build.
- **The API changes only what is sent.** Null puts the ranking pages' own back, and a
  target left out stays, so two people changing different ones do not undo each other.
- **People who can change the brief see "Set by you". Readers see "Set for this
  brief"**, because on a share link the first would not be true.

## Consequences

Two drafts for one keyword no longer compare when one brief has a changed range. The
mark is there to say so. Anything that shows a brief's ranges, such as an export, has
to look for `original` and `words.goal` and show both.

A range that was set stays as it was when the ranking pages change, even if they come
to agree with it.
