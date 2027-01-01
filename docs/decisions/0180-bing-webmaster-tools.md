# 0180: Bing Webmaster Tools is a source of figures for a site

**Status:** accepted (2026-12-31). Follows Search Console
([0071](0071-search-console-figures.md), [0086](0086-keeping-search-history.md),
[0095](0095-integrations.md)) where Bing allows. First run against a real Bing
account, one small site, on 1 January 2027.

## Context

Read from Bing's own documentation on 31 December 2026:
[overview](https://learn.microsoft.com/en-us/bingwebmaster/),
[access](https://learn.microsoft.com/en-us/bingwebmaster/getting-access),
[OAuth](https://learn.microsoft.com/en-us/bingwebmaster/oauth2),
[protocols](https://learn.microsoft.com/en-us/bingwebmaster/api-protocols),
[methods](https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.iwebmasterapi),
[SOAP and POX retirement](https://www.bing.com/webmasters/help/soap-pox-api-deprecation-s0appox01),
[search performance](https://www.bing.com/webmasters/help/search-performance-c680da36).

- **Signing in** is an API key or OAuth 2.0. A person has one key, for every site they have
  verified. No read-only key is described, and the same interface can change things. OAuth
  needs a client registered for each install, and its page contradicts itself on the token
  address and on how to refresh.
- **What it gives:** daily totals of clicks and impressions (all of Bing: web, chat, news,
  images, video); searches and pages with average position (web only); the same for one
  page's searches; daily figures for top searches; six months of crawling; crawl errors;
  links from other sites; sitemaps.
- **By day or by week:** totals and crawling are "updated every day", searches and pages
  "every week". Whether a row stands for a day or a week is not said.
- **How far back:** not said for traffic. Crawling is the last six months.
- **Limits:** error codes for throttling, and no numbers.
- **What can't be split:** no method takes a date range, country, device or search type.
- **AI answers:** nothing in the API. The website's AI report can only be exported by hand.
- **Not said:** how position is scaled, how many searches or pages a list holds.
- **Text goes without quotes.** Microsoft's samples quote it. On a real account (January 2027)
  Bing then refused every address, and found nothing for any search.

## Decision

- **An API key, not OAuth.** A workspace can hold several. Each is checked with Bing, stored
  encrypted under the install's link key and never sent back.
- **A new app, `bing`.** Each site has at most one Bing site, offered in order of how well its
  address matches, so nothing is counted twice.
- **Import everything that gives figures**, and keep it for good. An answer adds to what is
  held and replaces the same day. What Bing no longer sends stays, and so does the figure of
  a settled day (over 28 days old) that comes back smaller. A crawl error Bing stops
  reporting is marked closed.
- **Not asked for:** the search-by-page methods that give the same pairs seen from the other
  side, the address lookups (no dates), connected pages (the answer isn't described), deep
  links (retired), keyword research (all of Bing, not this site) and submission quotas.
- **By week is read from the dates**, not assumed: with no two closer than five days apart,
  the lists are called weekly.
- **Position is kept exactly as Bing sends it** and shown through one function, with no
  scaling until a real account shows what the number means. Below 1 counts as unknown.
- **A missing figure is unknown, never zero.** Totals (all of Bing) and search and page rows
  (web only) are never reconciled.
- Imports run as background jobs, one request at a time, pausing when Bing throttles, then
  once a day. Only the codes for a bad or blocked key mark a key refused.
- **An import that stopped carries on** where it was if a person starts it again within a day,
  asking again for what was given up on or refused one at a time. The daily turn always starts
  afresh. A request Bing never answers is left out after a few tries, and counted; when nothing
  is answered, the import fails.
- **Figures outlive the site and the key.** They are deleted only by typing the Bing site's
  address.
- The workspace export holds every figure and never a key.

## Consequences

One key reads every site of its owner and could change things at Bing; this app only reads.
Each search, page and linked page costs one request a turn, so a large site's import is long.
Nothing can be split by country or device, and there are no AI-answer figures.

On the one real account so far, daily totals went back 16 months, searches and pages were by
week over 14 months, and positions were whole numbers from 1 to 79, which read as places in
the results. Average click position was always -1, which is no answer. How long the lists get
on a large site is still not known.
