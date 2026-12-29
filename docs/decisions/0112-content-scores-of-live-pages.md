# 0112: Live pages are scored without making briefs or drafts

**Status:** accepted (2026-12-29). Builds on [0110](0110-a-sites-pages.md) and
[0111](0111-target-keywords.md).

## Context

A score needs a brief for the keyword and the page as the editor would hold it. Making a real brief and draft for
each page would fill Briefs with work nobody asked for.

## Decision

- **What the builder makes for a keyword is kept on its own**, one for each keyword and market in a workspace
  (`KeywordBrief`), and never shown in Briefs. Pages with the same keyword share it. It is used while a build now
  would give the same: the same builder version and score split. Otherwise it is built again, from the cache where
  it can be.
- **A page's own brief comes first**, if it has a finished one for the same keyword, with any terms people changed. The
  page's score then matches its editor.
- **Optimising a page starts from the kept one** instead of building again, unless the person asks for more
  keywords or picks the ranking pages. It costs nothing, so the budget isn't asked.
- **The server turns the page into the editor's document itself** (`engine/draftdoc.py`), as there is no browser to do
  it. It reads the HTML with html5lib, which follows the same rules as browsers. It works out no score: that is
  still the scorer's job. `backend/tests/fixtures/draft-html.json` holds what the real editor makes of a set of awkward
  pages, and tests on both sides hold to it, so a change to what a draft can hold fails until both agree.
- **The SEO title and description are left blank**, as they are when a page is imported.
- **The page is read before anything is built**, so a page that can't be read never costs a brief. Reads keep to the
  site's pace ([0063](0063-one-pace-per-site.md)).
- **One job scores the site, one page after another**, on a thread of its own so briefs don't wait behind it. Each
  page is saved as it is done. A failure is kept with its page and the rest go on. A run picked up after a
  crash skips what it had done.
- **Stopping ends the job.** The worker checks before each paid request and each page, so a request already sent is
  still paid for, and is kept in the cache.
- **The cost shown is the most it can be**: each page from the paid reader, and a build for each keyword without a
  brief. The run is refused if it could now cost more than was agreed.
- **A score is kept with the keyword it was for.** When the target keyword changes the score stays, marked as old. A failed
  try doesn't remove it either.

## Consequences

Scores go stale when a page or the ranking pages change. Each has its date, and nothing is scored again until
someone asks.
