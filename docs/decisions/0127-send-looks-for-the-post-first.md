# 0127: Send looks for the post before making one

**Status:** accepted (2026-12-31, issue #500). Follows [0055](0055-wordpress-write-paths.md) and [0068](0068-wordpress-publishing.md).

## Context

A draft brought in from a live page was sent to WordPress as a new post. The site then had two: one with a number on the end of its address, or, when a
page was sent as a post, two with the same address, as WordPress keeps slugs apart only within one type.

## Decision

- **One mechanism: a draft can be linked to a post it didn't make.** From then on it is an ordinary update. How the post was left isn't known, so the
  first update always has to be agreed to, by the rule that was there already. Linking and unlinking write nothing in WordPress. A link can be undone until something has been sent.
- **Two rules find the post, in this order.** The page the draft came from: the page the brief is for, or else the address it was imported from, if that is on
  the connected site. Then any post or page with the slug the draft would ask for. The first is matched on its whole address, not the slug alone. A post in the trash doesn't count.
- **It is asked before sending, on the screen, and again in the worker** before anything is written, and once more after images are uploaded. So the API, an agent, or a post that
  appears meanwhile can't make a second one unnoticed. The worker stops with `exists`, and is answered as the other questions are: `overwrite` with the version that was shown, or `as_new`.
- **A page the draft came from is suggested. One that only shares a slug isn't:** it may have nothing to do with the draft.
- **A new draft beside a post is always a draft,** and Status becomes Draft, so the next update doesn't put it live.
- **A linked post keeps its slug while the draft has none.** The keyword's would move a live page. If the draft has one that differs, the move is shown first, from and to.
- **Permission goes by the post that was found,** not by the status chosen for a new one.
- **Two briefs may be linked to one post.** Each is asked if the other changed it, and the choice names the other brief.
- **If the site can't be asked, nothing is taken to be missing.** The send tries again, then fails, as for any other request.

## Consequences

- A first send makes a few more requests, two or more for each post type the site has.
- A page used as the site's home page isn't found by its address, as WordPress doesn't tell an Editor which one it is. It can be linked by hand.
- A page made with a page builder may show the builder's own copy and ignore the new text. The guide says so.
- A script that sent several drafts with one slug now gets a `conflict` for the second. It can send `as_new`.
