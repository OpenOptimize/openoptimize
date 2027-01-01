# 0196: The Indexing screen keeps Google's words, and someone's own check goes first

**Status:** accepted (2026-12-31). Follows [0110](0110-a-sites-pages.md) and [0195](0195-asking-google-about-each-page.md).

## Decision

- **Google's reasons are shown in Google's words,** so they can be looked up there. Ours is a sentence beside each on what it means and what to do. The API gives a sentence,
  not a name from a list, and Google's [help page](https://support.google.com/webmasters/answer/7440203) words some differently, so reasons are matched by letters and figures
  alone. One we don't know is shown as it is, with no meaning beside it.
- **A page Google hasn't answered for is "not checked yet",** and is in neither count. The chart has two lines, indexed and checked, because during a first round the first rises
  only as the second does. A day with no checks is a gap.
- **Google's address and the page's own are shown only when they are another page.** One that differs only by http or https is the same page here
  ([0059](0059-site-index.md)).
- **Clicks are the last 28 days with figures,** as the order of checking uses. With no figures there is no column.
- **Check now is a job of its own, and goes first.** Checks made by themselves stop after the page they are on and go to the back of the queue. It may use all 2,000 of the day, so
  the 200 kept back are for this. More pages than are left is refused before it starts, counting what is still waiting. One property that fails doesn't stop another's pages.
- **It has the person's authority, not the workspace's:** it stops if they lose their role. How far it got is read from when each page was last asked about, so it goes on from
  there after a restart. One at a time for each site.
- **"Ask to index" is a link to Search Console,** offered where nothing on the page itself stands in the way. Google's Indexing API takes only
  [job postings and livestreams](https://developers.google.com/search/apis/indexing-api/v3/quickstart). The link is the one Google sends with each answer, used
  only when it leads to search.google.com.
- **Owners and admins only,** as other Search Console screens are.

## Consequences

- All of a site's pages are read each time the list is, as in Pages.
- With one worker thread, someone's check can wait up to five minutes behind another person's, which then goes behind every other that waits.
- What Google's own link opens, and whether it lands on the page for every account, needs a real account to prove.
