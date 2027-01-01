# 0174: Pages that moved

**Status:** accepted (2026-12-31, issue #437). Follows [0110](0110-a-sites-pages.md) and [0170](0170-marks-on-charts.md).

## Context

Google's figures are by address. When a page moves, one address stops and another starts, which looks like a page dying and a new one doing well. Since 0110 a read that meets a redirect already makes the old address an alias of the new page. But nobody could see it, undo it, or say that a page had moved where there is no redirect.

## Decision

- **An address leading to a page (`sites.PageUrl`) is the whole join.** Everything that adds up figures by page goes through it, so pointing the old address at the new page joins them everywhere, and there is no second way to join that another part could miss. Imported figures aren't touched.
- **`changes.Move` keeps what is needed to show a join and undo it**: both addresses, every address that came along with how it stood before, the page they had, who said so or that it was a redirect, and the day. One row for each pair of addresses.
- **Undoing lasts.** The row stays, marked as apart, and a read asks before it joins (`indexing.APART`). It then only marks the page as redirected. The same holds if the new page has moved on since or gained a slash, if the redirect is turned around, for every address that was taken back with the old one, and for a canonical between the two. Otherwise the next weekly read would join them again.
- **The addresses of a page are a tree**, each leading to the one it moved to and the page's own at the root. Undoing a move cuts that one branch with all that grew on it, worked out when it is undone and not from what was true when it was joined. A redirect the site turns around turns its move around. The page with the addresses then stands in for the one at the other end. When it moves on, or the two are taken apart, each page gets its own address and history back (`changes.moves.Homes`).
- **Undoing takes back exactly what that join brought.** After A moved to B and B to C, undoing the second gives B both its own address and A's. Undoing the first gives A its own and leaves B with C. It is the same whichever step was joined first: what moved to an address goes where that address goes.
- **A move counts only while its two addresses are one page.** Joined to one page and then to another, the old address is with the last, and the first move is forgotten, or it would come back once the two met some other way. Undoing it makes the old address a page of its own.
- **A page that moved to an address nobody knew was one page all along.** Undoing makes a new page for the old address.
- **A canonical is no move**, and nor is a change of capitals, a last slash or `www.`. They are aliases as before and aren't listed.
- **Joining by hand never reads the page.** The new address must be a page the site lists. The old one can be any address, known or not, so a list of redirects from an old domain can be pasted. The app sends a long list 100 at a time, so other work waits seconds and not minutes. One that can't be joined holds up none of the others.
- **Rows kept by page stay with their page**: what each said (0172), target keyword, content score and brief. The page log reads both pages' rows as one. The new page's keyword, score and brief are the ones used. Moving rows would make undoing a guess.
- **Pages belong to the workspace, so a join holds for every site.** Each site that listed the old page lists the new one instead, if it covers it, as a read would do.
- **The Search Console screen and the public API's `page` stay by address**, as Google counts and as people compare them with Google's own screen. Both addresses open the one page.
- **SEO tests**: a page that moved in the weeks compared isn't used as a similar page, and a tested page's move is listed among its other changes.
- **Redirects from before this** are given a row by the migration, with no day. An address that only came along, as a page named it with a canonical, has none of its own: it goes back with the page it came with.
- **Locks**, in the order of 0040: the workspace, its sites by id, the workspace's lock for pages, the pages, their addresses, the sites' lists. The lock for pages means no address changes hands meanwhile.
- **Who:** everyone who sees the site's changes sees the list. Joining changes every figure shown for both pages, so it is for owners and admins.

## Consequences

- The day of a redirect is when a read first saw it. With weekly reads that can be a week late.
- If two addresses were live at once and both showed in one result, Google counted an impression for each, and the joined page has both.
- A site that listed the old page and doesn't cover the new one loses it from its list, with its figures. Undoing puts it back.
- An old address on a domain the site doesn't cover adds no figures, as a site's figures are those of what it covers. Joining says how many.
- An address joined to another is never read again, so if it comes back to life it stays part of the other page until someone separates them.
