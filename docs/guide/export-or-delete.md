---
title: Export or delete a workspace
description: Download everything in a workspace as one zip file, or delete the workspace for good.
---

An owner or admin can export a workspace; only an owner can delete one. Both
are in **Settings → Workspace**.

## Export a workspace

1. Open **Settings → Workspace** and choose **Export workspace**.
2. The export is made in the background. You can leave the page while it
   runs; it is listed there when it is ready.
3. Choose **Download**.

The download is a zip file. It holds:

- every brief, as built, with its instructions;
- every draft, as the editor stores it (JSON) and as Markdown with its SEO
  title, description and social sharing fields;
- each brief's instructions as Markdown;
- the images uploaded into drafts, which the Markdown drafts point to;
- share links, with their label and what they allow, but not the part of the
  address that opens them;
- invites, without their links;
- the people in the workspace: name, email and role;
- the workspace's name and score split;
- its sites, their pages and what was read from each (`sites.json`,
  `pages.json`), the links on each page (`page-links.json`) and
  what the addresses they name answered (`link-checks.json`), the target
  keywords people chose (`page-keywords.json`), the pages and ideas taken off
  Opportunities (`dismissed-pages.json`, `dismissed-ideas.json`), saved reports
  (`saved-reports.json`), searches chosen to follow (`followed-searches.json`), saved filters shared with the workspace (`saved-filters.json`), each site's
  brand words (`brand-words.json`), page groups and keyword groups (`page-and-keyword-groups.json`),
  the sites each person pinned or hid in All sites (`site-choices.json`), how each person arranged
  Overview (`overview-layouts.json`), groups of sites, private ones included (`site-groups.json`,
  `grouped-sites.json`), sites that moved (`site-moves.json`), and pages' content scores (`page-scores.json`) with
  what they were scored against (`keyword-briefs.json`);
- the websites drafts are sent to, each brief's post there and every send
  (`publish-connections.json`, `publications.json`, `publish-attempts.json`);
- the Search Console figures imported for its sites (the files that start with
  `search-`). Each figure gives its page's address and its search by number, and
  `search-addresses.json` and `search-queries.json` say what each number is;
- what Google said of each page's indexing, with every change, each day's count
  and the sitemaps (the files that start with `index-`), and Core Web Vitals
  (`web-vitals-sites.json`, `web-vitals-pages.json`);
- the notes people put on its sites' charts and the pages each is about (`notes.json`,
  `note-pages.json`);
- SEO tests, with the pages each is of (`seo-tests.json`, `seo-test-pages.json`);
- how its sites' pages changed, with what each said (`page-versions.json`);
- which of its pages moved, and from where (`page-moves.json`);
- the alerts of its sites (`alerts.json`), and which checks are on for each and with what limits
  (`alert-checks.json`);
- what every paid call cost (`usage.json`) and the monthly budget
  (`budget.json`).

It never holds passwords (yours or your websites'), sign-in sessions, access tokens, webhooks or their
secrets, Google connections, reset links, or the install's search provider and
Google keys. Make new tokens, webhooks and connections wherever you take the
data. If a draft or its instructions has a
share link, invite link or key pasted into it, that part of the text is
replaced with `redacted`.

The download works only for the person who asked for it, and only for 24
hours. After that it is deleted and you can make a new one. Making a new
export replaces your earlier one.

## Delete a workspace

Deleting cannot be undone. Export the workspace first if you might want
anything back.

1. Open **Settings → Workspace** and choose **Delete workspace**.
2. Type the workspace's name exactly as it is shown.
3. Choose **Delete workspace for good**.

This deletes every brief, draft, image, share link, invite, access token,
webhook, Google connection, imported Search Console figure, website connection
and queued job in the workspace, and any exports of it. Posts already sent to a
website stay there. Every share
link and token stops working at once. Anyone signed in who has no other
workspace is signed out; someone with another workspace, you included, moves
to it.

People who belong to no other workspace lose their account. Someone who is
also in another workspace, or whose work is still in one, keeps their
account.

Google isn't told that a connection was deleted. To end the access there too,
[disconnect](search-console.md#disconnect) first. A connection the whole
organization shares stays until its last workspace is deleted.

Search results and pages that OpenOptimize has fetched are kept in a shared
cache on the server (`.cache/`), not in the workspace, so they stay. On an
install with one workspace, the next visit shows first-run setup.

Next: [How the score works](score.md).
