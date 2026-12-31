# 0161: Saved filters, and lists too long for an address

**Status:** accepted (2026-12-31). Builds on [0160](0160-filters-every-site-screen-shares.md) and
[0040](0040-workspace-export-and-deletion.md). Refs #437.

## Context

Filters are kept in the page's address, so a link opens the same view. People also want to use the same ones again without
finding the link, and to paste lists of thousands of queries. Gunicorn takes a request line of 4,094 bytes by default.

## Decision

- **A saved filter belongs to one site** and has a name. It is private until whoever made it shares it with the workspace. Anyone who can see
  the site's pages can save one. Sharing needs the right to change briefs, so someone who only reads can't.
- **A shared one is changed or deleted by whoever saved it, an owner or an admin.** Only whoever saved it can rename it: a name that is already taken would give away a private one. Nobody else can tell a private one exists, owners
  included.
- **Choosing one copies its conditions into the address.** A link then opens the same view whatever happens to the saved filter later.
- **A screen offers only those it can use whole.** Leaving out one condition would show other rows under the same name.
- **Filters longer than about 3,000 characters are kept on the server**, and the address names them by id (`filters=kept:…`). The same ones are kept
  once for each site and never changed, so a link to them always opens what it did. They go with the site.
- **Both are one table each** in the app `filters`. Saved filters are read again and checked when they are used, not only when they are saved. A saved one
  the screen can't read in full isn't offered, and kept ones it can't read say so and aren't used.

## Consequences

- Shared saved filters are in the workspace's export. Private ones aren't, because an owner who exports isn't meant to see them. Kept lists aren't either: they only serve links to this server.
- When someone's account is deleted, their private filters are seen by nobody. They go with the site or the workspace.
- Kept lists aren't cleaned up, because nothing says whether a link is still in use. Each can have up to 50,000 lines and 2.5 MB, the most Django takes in one request.
- Two people can each have a filter of the same name. One person can't have two on one site.
