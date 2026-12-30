# 0127: The draft a save replaces is kept when it would be missed

**Status:** accepted (2026-12-31, issue #76). Follows [0038](0038-one-lock-order-for-drafts-and-jobs.md), [0052](0052-draft-done-state.md) and
[0060](0060-postgres-keeps-a-briefs-rows-in-its-workspace.md).

## Context

A save wrote over the draft and nothing remembered what was there. Deleting a section, or a sync that replaced the text, could not be undone after
the page was closed. Keeping every save would be hundreds of copies a day of nearly the same text.

## Decision

- **A save keeps the draft it replaces if any of these is true:** ten minutes have passed since the last version, someone else or another route (the app, a share link,
  the Google Docs add-on, the API) saved it, an image goes that the last version doesn't have, or 25 words have gone since the last version that it doesn't have.
  The count adds up over saves, so deleting a little at a time counts. At most about two sentences of saved writing can go without a copy.
- **A word is still there if a run of five words with it in is still there.** Common words then don't hide a new paragraph being deleted, and moved text loses nothing.
  The run is looked for with the text's capitals and punctuation left out. Thai, Chinese, Japanese and other text with no spaces counts by character.
- **It is worked out in Python.** It only decides yes or no. It counts no terms, gives no score, and none of its counts is shown. In the scorer it would be skipped for a brief with
  no data yet, and a scorer that failed or was slow would decide whether writing is kept. If the comparison itself fails, the version is kept and the save goes on.
- **A version that can't be stored stops the save.** The browser still has the typing and tries again.
- **Some moments are kept and labelled:** an imported page and a draft marked done, as they are, and the draft before the add-on or the API takes over from
  another route. After that the add-on and the API follow the same rules as anyone, so an agent adding thirty links doesn't make thirty copies.
- **A draft the same as the last version is not kept again.** That version records the later revision and takes the label.
- **A version holds all that a restore would put back:** the text, SEO title and description, slug, excerpt, featured image, social sharing, and the facts marked covered or
  missing. It also notes the score, words and scorer at the time, a digest of what the score was worked out from, and who saved it and how. Skipped links, the AI check and the done mark
  stay with the draft.
- **People, links and images are plain ids and names,** as 0052 does for done. Deleting any of them never writes to a version.
- **Share links share an allowance of 250 MB of each brief's history** (`OPENOPTIMIZE_MAX_LINK_HISTORY_MB_PER_BRIEF`). A link can save 2 MB many times a minute, so without
  one it could fill the disk. It counts every version whose text came through a link, its properties too, whatever its label says: the add-on is told by a header anyone can send. Past it, saving still works and a link
  replacing a link's text keeps one version an hour. Text last saved by anyone else is always kept, so a link can't use up what protects the team's work.
- **Locks:** a version comes after the draft and before the link targets. It points at the workspace, so a save through a link now holds the workspace first, as other saves do.
- **Each share link and guest notes the draft's revision when they were given it.** Those from before the upgrade note the one they had then. Nobody is shown history by this record alone. When outside
  writers are, it is what keeps text removed before their time from them.
- **Versions are kept until the brief is deleted.** They are in the workspace's export. A copied brief starts with none.

## Consequences

- Formatting, reordering, and changing a link's address count as no words lost. Only the ten minutes cover them.
- Two people using one login look like one person.
- A guest has no allowance. They sign in to an account someone here gave them, so they are trusted with the disk as members are.
- Once links have used up their room, one link can replace another link's text with no copy for up to an hour.
- Symbols and emoji aren't counted as words. Only the ten minutes, and someone else saving, cover them.
- History takes room: a version of a 2,000 word draft is about 7.5 KB once Postgres packs it, measured on made-up drafts. Fifty of them on a thousand briefs is about half a gigabyte, in backups too.
- A draft from before the upgrade is kept at its first save after it.
