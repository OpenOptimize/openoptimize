# 0127: Send looks for the post before making one

**Status:** accepted (2026-12-31, issue #500). Follows [0055](0055-wordpress-write-paths.md) and [0068](0068-wordpress-publishing.md).

## Context

A draft brought in from a live page was sent to WordPress as a new post. The site then had two: one with a number on the end of its address, or, when a
page was sent as a post, two with the same address, as WordPress keeps slugs apart only within one type.

## Decision

- **One mechanism: a draft can be linked to a post it didn't make.** From then on it is an ordinary update. How the post was left isn't known, so the
  first update always has to be agreed to, by the rule that was there already. Linking and unlinking write nothing in WordPress. A link can be undone until something has been sent.
- **Three rules find the post, in this order.** The page the draft came from: the page the brief is for, or else the address it was imported from, if that is on
  the connected site. Then a post at that address with something else after the `?`. Then any post or page with the slug the draft would ask for. The first is matched on its whole address, with its query string, whatever its capitals. Only known
  tracking parameters are ignored, and `?p=` is trusted only on the site's home address. With any other difference (`?ref=`, `?lang=fr`) it may be that page or another, so it is asked about and not suggested. A post in the Trash doesn't count.
- **Every kind of public post is looked through, even those the connected user can't edit.** WordPress leaves pages out of what it tells an Author it has. Such a post is shown, without the
  choice to update it. The site's own home address is kept with the connection, as WordPress can be in a folder of its own. A connection from before this learns both at its first look. Before the page is said
  to be missing, the site is asked once more for its types, as one may have been added.
- **It is asked before sending, on the screen, and again in the worker** before anything is written, and once more after images are uploaded. So the API, an agent, or a post that
  appears meanwhile is noticed too. The worker stops with `exists`, which is answered as the other questions are: `overwrite` with the version that was shown, or `as_new`.
- **What updating would do is said where it is offered:** what the draft replaces, a live address that would move, from and to, and a status that would change. A script is always asked
  before a published or private post moves, even if it sent `live`, and again if the slug has changed since: it may know of the words and not of the slug.
- **A post waiting for review stays so** unless someone chose a status for this draft.
- **A page the draft came from is suggested. One that only shares a slug, or most of an address, isn't:** it may have nothing to do with the draft.
- **A new draft beside a post is always a draft,** and Status becomes Draft, so the next update doesn't put it live.
- **A linked post keeps its slug while the draft has none.** The keyword's would move a live page. If the draft has one that differs, the move is shown first, from and to.
- **Permission goes by the post that was found,** not by the status chosen for a new one.
- **Two briefs may be linked to one post.** Each is asked if the other changed it, and the choice names the other brief.
- **If the site can't be looked through, that is its own question.** The send tries again where that may help, then stops with `unchecked`: send a new draft anyway, or try again. A page that was found and couldn't then be read is named. One kind of post
  that can't be read doesn't hide what the others have. Failing instead would leave a site that blocks one address unable to take a first send at all.
- **A look has one time limit,** 10 seconds on the screen and 30 in the worker. It asks for each kind of post once where it can, the likeliest first, and stops when the page the draft came from is found.

## Consequences

- A first send makes a few more requests, about one for each kind of post the site has.
- Two drafts with one slug sent to a site in the same few seconds can still both be made, as each looks before the other is there. WordPress then numbers the second if they are of one type. A lock would have
  to be held while the site is asked.
- A page used as the site's home page isn't found by its address, as WordPress doesn't tell an Editor which one it is. It can be linked by hand.
- A page made with a page builder may show the builder's own copy and ignore the new text. The guide says so.
- A script that sent several drafts with one slug now gets a `conflict` for the second. It can send `as_new`.
- A script that changes the slug of a live post now gets a `conflict` first. It can send the choice it is given.
