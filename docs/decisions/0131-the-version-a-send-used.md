# 0131: The version a send to WordPress used

## Context

A send already keeps the rendered post (0068), but not the draft it was made from. After a few more edits, there is no way to go back to what is on the site.

## Decision

- **A send keeps the draft as it read it.** Someone may save again while the images go up, so taking the draft at the end could keep words that never went.
- **"Sent to WordPress" is added only once the post is there.** A send that fails leaves an ordinary version. A post found after a lost answer labels the version that request held.
- **The attempt holds the version's id** beside its revision and score, so a retry uses the same one.
- **One label for each version,** with who sent it and when. Sending the same words again moves the label's time. The version keeps
  its own date in the list, as a lost post can be found days later.
- The version is written in a transaction of its own, holding the workspace and then the brief. The job's row is never held while waiting for a brief.

## Consequences

- Sends made before this have no version, and none is made up for them.
- The label doesn't name the site. Publishing lists each send.
- Restoring that version doesn't change the post. It is sent again like any other draft.
