# 0190: Addresses crawlers ask for that were never there

**Status:** accepted (2026-12-31, issue #517). Follows [0187](0187-the-crawlers-screen.md).

## Context

Crawlers, and AI tools most of all, ask for addresses a site never had. Some are links someone typed wrongly, and some are made up by an AI tool. Each is a visit that gets nothing, and people who follow the same link get nothing either. The page that was meant often exists, a few words away.

## Decision

- **An address is on the list when it was only ever not there.** It was answered with 404 or 410 in the dates chosen, nothing in the whole log shows it answered with less than 400, and no page of the site is known by it. One that once worked is an old page, which is a different thing to fix.
- **Whoever asked counts when deciding that it once worked,** fakes too, as the answer is the site's own.
- **The closest page is found by a fixed rule** about the words in the two addresses:
  - Only the last part of each is compared, as pages in one folder all share the rest. An ending such as `.html`, small words, years and a final "s" are left out. When the last part is only `index` or a year, the folder it is in is compared.
  - At least half of the words in the two together have to be the same. Twice the number they share is divided by how many both have.
  - A number has to match, so part 3 is never sent to part 2. One inside a word counts too, as in `v2`. A number alone is never enough, so `/page/2` has no closest page.
  - What they share has to tell the page from most others: a word or a number that no more than 100 pages have in their last part, or two that no more than 100 have together. The two are looked for among the three rarest. On a site where every address says "widget", that word alone tells nothing apart. It also keeps an export short.
  - When all of their words are the same, that is enough on its own for up to 100 pages. With more, as on a site with `/plumbing/` in a folder for every town, a word of the folders has to be the same too.
  - Pages that differ only after the `?` aren't suggested, unless one of them has nothing there.
  - Of those equally close, the one that shares more of the folders comes first, then the same host, then the shorter address, then the alphabet.
- **When none is close, it says so.** A wrong suggestion is worse than none.
- **It only suggests.** Nothing is redirected from here, as the site's own server does that.

## Consequences

- The log goes back only as far as it was kept, so a page taken down before that looks like one that never was. The screen says "in this log".
- An address that was ever redirected isn't listed. The log doesn't say whether a request came over http or https, so on a site that sends all of http on, one first asked for over http looks like it once worked.
- Two addresses for one thing in different words, or in two languages, aren't found to be close.
- The rule has nothing to do with how a draft is scored, and shares no code with it.
