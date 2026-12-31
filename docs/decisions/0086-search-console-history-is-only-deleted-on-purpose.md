# 0086: Search Console history is only deleted on purpose

**Status:** accepted (2026-12-26). Refs #407. Which account carries on was changed by
[0140](0140-several-google-accounts.md). Changes
[0071](0071-search-console-figures.md), which deleted a property's figures once no site used
it. Builds on [0070](0070-google-connection.md) and
[0082](0082-work-that-comes-round-again.md).

## Context

Google keeps 16 months. A day older than that is only here, so once deleted it is gone for
good. Until now, taking a property off its last site deleted everything held for it, with one
gray line on the screen to say so. Deleting the site did the same and said nothing.

There are three different things someone can want: the connection ended, the imports stopped, or
the figures gone. Only the last should delete anything.

## Decision

- **Losing the connection deletes nothing.** That covers a disconnect, access withdrawn or
  expired, and the account losing the property. Imports stop, the site's row says why, and the
  figures can still be read.
- **The person who connected leaving, or losing their role, doesn't end the connection.** It
  belongs to the workspace or organization, which goes on importing with it, as 0082 says. If
  they withdraw access at Google, that is the case above. Any owner or admin can disconnect it.
- **Any account that can read the property carries on with the same history.** Figures belong
  to the workspace and the property's address, not to the account. If the connection a property
  was chosen with is gone, the other level's is used, organization or workspace. If it is still
  there but can't read the property, someone picks the property again through the one that can.
  The next look asks for every day not held that Google still has, so the gap is filled up to
  16 months back.
- **Stopping is not deleting.** The switch of 0082 stops new days. Taking a property off its
  last site, or deleting that site, also stops them and keeps the history. A property with
  nothing imported just goes. Provisional days ([0085](0085-provisional-search-console-days.md))
  aren't history: they are never listed or warned about, and go with the property.
- **Kept history has a place: Settings, Sites, under the list of sites.** It belongs to the
  workspace and to no site. It lists each property and the days held. Any site in the workspace can use it
  again from **Choose properties**, even with Google away, since the workspace already has it.
  Its switch is as it was left, so new days follow once Google can be read. Nothing is imported
  for it meanwhile.
- **Deleting is its own step.** Only a property no site uses can be deleted. Taking it off its
  last site, or deleting that site, asks which of the two is wanted, with keeping chosen. If
  someone chooses to delete, the property is kept first and the warning comes next, so closing
  the window loses nothing.
- **The warning names the property, the days held and the first and last of them.** It says
  Google keeps only 16 months and older days can never be recovered. The property's name has
  to be typed.
- **The server checks all of it.** The request carries the typed name and what the person was
  shown: the days, and how many kinds of figures those days have. It is refused if the name is wrong, if what is held is different now, or if a site
  uses the property again. So a stale screen can't delete more than was shown.
- **There is no grace period.** The property is marked and a job starts at once, a day at a
  time. From then on no site can take it up. The mark is the only thing the job obeys, so
  neither a removal queued before this change nor an unused property can start one. An export
  started after it leaves the property out.
- **What Google refused one account doesn't hold back another.** 0081 leaves a refused kind
  alone for a while. That now counts only for the connection it was said to.
- **Deleting a workspace still deletes everything in it**, behind its own warning
  ([0040](0040-export-and-delete-a-workspace.md)).

## Consequences

- Kept history takes room until someone deletes it, which can be 12 GB for a big property. No
  one is reminded.
- An install where an admin takes a property off and moves on keeps figures nobody asked it to
  keep. The list is there so they can be found.
- Someone who manages the workspace can use kept history on a site without their Google account
  being able to read the property. They could already read those figures here.
- A domain property and an address property of the same site are separate, with their own
  history.
