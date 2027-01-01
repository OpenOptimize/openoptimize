# 0192: What alerts say about crawlers

**Status:** accepted (2026-12-31, issue #517). Follows [0187](0187-the-crawlers-screen.md) and [0210](0210-alerts-engine.md).

## Context

Someone who blocks an AI tool by accident, or whose server starts to fail, finds out weeks later from their traffic. The daily totals show it within days.

## Decision

Four checks read the daily totals the Crawlers screen shows, of requests for pages not shown to be someone else's. The limits in brackets are the ones people can change.

- **A crawler stopped coming.** A search or AI crawler that came on at least half the days for 28 days, with 20 requests or more (20), and then on none of 5 days or more (5). One that skips days is given longer: more than twice the most days in a row it had skipped, and 14 at most, so that one long gap doesn't hide the next. It has to have at least 14 days of log before it left. Other kinds come and go too much to say anything of.
- **More errors.** The share of requests answered with an error over 7 days, beside the 7 days before it rose: up by at least 100% (100), and by at least 20 errors more than the same share would have given (20). A site that already failed a lot can't double, so it is also told when as much less goes well. Less than 0.1% of requests is never told. Server errors (500 and over) and missing pages (404 and 410) are two alerts. Addresses that were never there ([0190](0190-addresses-that-were-never-there.md)) are left out, as anyone can make one up. So are those past the most addresses that are kept apart, as nothing says which of them ever worked. Here an address that was only ever sent on somewhere counts as one of those, as a site that sends every http address on to https does that with made-up ones too.
- **An AI crawler is turned away.** At least half (50%) of its requests over 7 days answered with 401, 402, 403, 429 or 451, and at least 10 of them (10).
- **Requests stopped coming in.** Nothing kept for 3 whole days (3) from a log that is sent to the site's address and had come in on at least 5 of the 7 days before. A site that few crawlers read is given longer, as a crawler that skips days is. Each day keeps whether any of it was sent to the address, so a file added by hand neither sets this off nor ends it.

And for all of them:

- **A day nothing came in for is unknown.** It counts neither as a day without a crawler nor as a day without errors. With more than 2 of 7 days missing, the checks say they can't tell.
- **The newest day is the last one that is over.** That is the day before the newest in the log, as nothing says that the newest is whole.
- **A log that ends more than 14 days ago says nothing new.** Last year's log added by hand would open alerts about last year. Each text says which days it is about.
- **When nearly every request fails its check, nothing is said.** The log then has a proxy's addresses, and every crawler would seem to have gone.
- **A crawler whose checks start to fail hasn't stopped.** When as many more requests in its name fail as used to pass, nothing is said of it. Someone who always posed as it doesn't hide that it left.
- **Once found, half the limit keeps it going,** so a problem right at its limit doesn't come and go. An AI crawler that hardly comes any more and is still mostly refused isn't said to be let in. Errors stay beside the week before they rose. Which week that is comes from going through the days again each time, as the alert that is kept can be of an earlier rise.
- **After 28 days a crawler that left, or a new level of errors, is how things are now,** and the alert ends. When errors had settled at a new level for a week and then rise again, the 28 days start again and the week before the second rise is the one they are beside. If only the second passes, the alert goes back to the first. It is still one alert, so if someone dismissed it, it stays dismissed until errors are down. A crawler turned away stays, for as long as it still asks.
- **They are looked at once a day,** from 2:00 UTC, so the last requests of a day have had time to come in, and again when a log file has been counted. Looking on every batch would run them every minute.

## Consequences

- A crawler kept out by robots.txt never asks for a page, so it shows as one that stopped and not as one turned away.
- A crawler that comes once a week is never said to have stopped.
- A log that arrives a day late is a day late here too.
