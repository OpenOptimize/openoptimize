# 0199: Core Web Vitals from Chrome's public figures

**Status:** accepted (2026-12-31)

## Context

Google publishes how fast real people found a page or a site, from people using Chrome: the [Chrome UX Report](https://developer.chrome.com/docs/crux/methodology), under CC BY 4.0. Its
[API](https://developer.chrome.com/docs/crux/api) gives the last 28 days, renewed daily, and its [History API](https://developer.chrome.com/docs/crux/history-api) up to 40 periods of 28 days, one ending
each week. Both are free, take one address and one kind of device at a time, and share 150 requests a minute for each Google Cloud project. A page too few people visit has no
figures. They need a Google API key.

## Decision

- **Only the History API is asked, once a week for each address on a phone and on a computer.** Its newest week is today's figure and the rest is the past, so a page costs two requests a
  week and has a chart on its first day. The daily API would be seven times the requests for a 28-day figure that hardly moves.
- **A new week counts as out from Tuesday, 04:00 UTC.** Google says it comes out on Mondays around then, without promising a time. The job runs daily and asks only about what it
  hasn't asked about since, so a page added midweek has its figures the next day.
- **Weeks Google no longer gives are kept.** A page that no longer has figures keeps its past and shows no current ones.
- **The key is the install's, `GOOGLE_CRUX_API_KEY`, and optional.** It is sent in the `X-Goog-Api-Key` header, [Google's general way](https://cloud.google.com/docs/authentication/api-keys-use), as Google's examples for this API put it in the address, where logs and
  errors would show it. Exports never hold it.
- **Someone starts it for each site,** as it uses the install's key. Owners and admins see it, as the clicks come from Search Console.
- **At most 75 requests a minute for the whole install,** counted in one row before each is made. Our minute and Google's start at different moments, so two of ours can fall in one of Google's.
- **It has a worker thread of its own** (`WORKER_VITALS_THREADS`), as it mostly waits. After five minutes a site makes way for another. Pages with most clicks go first.
- **When Google says its quota is used up, it waits 15 minutes and goes on.** A refused key or an API that is off stops it at once and is said, with a way to try again. Five
  addresses in a row without an answer, or none at all, stop it until the next day. Trying again asks about those at once.
- **Passing is [Google's rule](https://developers.google.com/speed/docs/insights/v5/about):** LCP, INP and CLS are all [good](https://web.dev/articles/vitals) at the 75th percentile. Without INP the other two decide. Without
  LCP or CLS it can't be told, which is **Not enough data** and not a failure.
- **No figures is an answer of its own.** "No data", "Not enough data" and "Not checked yet" are kept apart from each other and from failing, in the table and in the shares. The site's
  figures are never shown as a page's.
- **The share of clicks is over every click to the site's listed pages** in the last 28 days with figures, those without data included, so it can't look better by leaving them out. The clicks are from
  every kind of device, as imports don't keep a page's clicks by device. Without Search Console it is the share of pages.
- **The whole site is the origin of its home page.** For a site that is one folder, that takes in the rest of the host, so the screen names the host.
- **Google drops what follows a "?" from an address.** When the figures are for another address than the page's own, the page says so.

## Consequences

- 1,000 pages take about half an hour a week, and 10,000 about four and a half hours.
- A change shows slowly: each figure covers 28 days, and those can have ended ten days ago.
- What makes a page slow isn't here. The page links to Google's PageSpeed Insights.
- Only a real key can prove that this API takes the key in the header, the exact answer for a key limited to other APIs, and how soon after Monday a week is really out.
