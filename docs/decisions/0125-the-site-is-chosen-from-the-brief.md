# 0125: A brief's site is chosen where it is made and where its links are

**Status:** accepted (2026-12-31, issue #73). Follows [0053](0053-sites-scopes-and-markets.md) and [0123](0123-links-are-chosen-in-the-brief-panel.md).

## Context

Every new brief was written for the default site and the app had no way to say otherwise. Links need the right site, and must not offer a draft its own page.

## Decision

- **New brief has a Site row**, set to the default site, with every other site and "No site".
- **Links asks "Which site is this for?"** when the brief has none, and has **Change** when it has one. Anyone who can change the brief can choose. For everyone else a brief with no site has no Links button.
  It has none for anyone while the workspace has no sites.
- **Changing the site changes what is suggested and nothing in the draft.** Links already there stay, and so does what was skipped.
- **"This draft is for this page" saves the brief's page**, the one a brief made from a site's page already has. So it does what that does: the page isn't
  suggested, the brief's keyword is that page's target keyword unless another was set, and an empty draft brings in the live copy. **Clear** undoes the choice, though not an import.
- **A brief with a site has a page only from that site.** When the site changes to one without that page, the page is cleared. "No site" keeps it, in case the site is put back.
- **A page the draft was published to is still left out** whether or not it was chosen, and has no Clear.
- **Owners and admins can read the site's pages from Links**, with the most it could cost, and the same question when it could go over the budget. Others are told to ask one of them.

## Consequences

- `PATCH /api/briefs/{id}` takes `page`, an address. The page has to be one of the site's, or it is refused.
- A site whose pages haven't been found yet is still set up on its Pages screen.
