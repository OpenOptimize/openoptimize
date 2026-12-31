# 0129: Reading and restoring an earlier version

## Context

0128 keeps earlier versions of a draft. Someone has to be able to find one, read it and put it back without losing what is there now.

## Decision

- **Only people who can change the brief see History:** owners, admins and members. A viewer, a guest or a share link would see text taken out before they were let in, and who else
  has worked on it. That waits for the wider question of what outside writers can see (#245).
- **History opens from "Saved" in the editor's header** and takes the side panel's place. The draft's own editor stays behind it, still saving.
- **A version is dated by when its text was last saved, or last marked.** Naming one later doesn't move it.
- **Automatic versions by one person within ten minutes are one row,** with the rest a press away. Anything labeled is a row of its own, and is what **Key moments** shows.
- **The list shows the score from the time. Opening a version scores it again** in the browser, with today's brief and rules. When they differ, it says so and why. Old scores are never rewritten.
- **A restore puts back only what is selected,** and lists only what differs. The slug starts cleared once the draft has a post in WordPress, sent or linked by hand, or when that can't be checked, as a new one can change the page's address.
- **A restore is one write.** With the brief and draft held, the server keeps the draft as it is, an empty one too, and saves the old parts over it as a new revision, scored. If the draft moved, or it
  can't be kept, nothing changes. What is typed is saved first, and nothing can be typed until the server answers.
- **Undo is a restore of what was just kept,** so it is as safe.
- **Facts the brief no longer has, and images it no longer holds, are left out.** A chosen image that has gone becomes the first in the draft.
- **A version has one name.** Naming it again replaces the name, and a blank one takes it away.

## Consequences

- To take back one paragraph, open the version and copy it.
- A draft marked done shows as edited since after a restore.
- If the server's answer to a restore is lost, the next save is refused as stale and asks for a reload. The restore then shows, and what it replaced is in History.
