---
title: Crawlers
description: See which search engines and AI tools ask for a site's pages, which pages they miss, and what your server answers.
---

**Crawlers** shows which search engines, AI tools and other bots ask for a site's
pages, how often, and what your server gives them. Owners and admins can see it.

## Where the data comes from

It has to come from your server, or from what sits in front of it, such as
Cloudflare. **A script on your pages can't do this job.** Most crawlers fetch the
page and never run its scripts, so an analytics tag doesn't see them. The
server's log has every request, whoever made it.

Only crawlers are kept. Visits by people are dropped as they arrive, before
anything is saved. IP addresses are used to check a crawler is real, and then
deleted.

## Add a log file

1. Open the site's **Crawlers** and press **Add data**.
2. Press **Choose a file** and pick your access log.

These are read, gzipped or not:

- the combined format that Apache and Nginx use
- Cloudflare's logs
- JSON, with one request on each line

The file is read as it is sent and never stored. Adding the same file again
counts nothing twice, so you can add a log that overlaps the last one.

The list under the button says what was found in each file, and what was left
out and why.

## Send it from your server

To keep the screen up to date by itself, give the site its own address:

1. Press **Add data**, then **Create an address**.
2. Send requests to the address, with the secret in an `Authorization` header.

```bash
curl -X POST "https://your-install.example/api/crawler-logs/THE-ID" \
  -H "Authorization: Bearer THE-SECRET" \
  -H "Content-Type: application/x-ndjson" \
  --data-binary @requests.ndjson
```

Each line is one request, as JSON:

```json
{"time": "2026-12-01T09:30:00Z", "host": "www.example.com", "path": "/guides/", "status": 200, "user_agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "ip": "192.0.2.10", "bytes": 5120}
```

`time`, `path`, `status` and `user_agent` are needed. Without `ip` a crawler
can't be checked. Lines from an Apache or Nginx log can be sent as they are.
Sending the same request twice counts it once, so it is safe to try again.

The secret only works for this site. Press **New secret** to replace it: whatever
still sends the old one is turned away.

## Read the screen

The tiles at the top count the requests of each kind, and turn its line on or
off:

| Kind | What it is |
|---|---|
| **Search** | Search engines finding pages to list |
| **AI answers** | AI tools finding or reading pages to answer people |
| **AI training** | AI makers collecting pages to train models |
| **SEO tools** | Tools that collect pages and links for their customers |
| **Previews** | Apps making the card shown with a shared link |
| **Other** | Everything else that says it is a bot |

A gap in a line means nothing came in that day. It doesn't mean no crawler came.
Days are in UTC and the dates end yesterday, as today isn't over. Under the lists'
buttons it says when the log starts, how many days are missing, and when the last
data was for if it has stopped.

Under the chart are four lists:

- **Crawlers**: who came, and how many of their requests were checked. Press one
  to see the pages it asked for.
- **Pages**: each address, which crawlers asked for it, when the last one did and
  the status code it got. Press one to see its history. A page of your site also
  shows its clicks from Google and its next step.
- **Status codes**: what your server answered. Press one to see the pages behind
  it.
- **Not visited**: pages of your site no crawler asked for on these dates, with
  the last time one did. Choose **AI, both kinds** first to see the pages no AI tool
  has read.

With a status code chosen, **Pages** counts only those answers, and the last visit
is the last one that got it.

## Is it really Googlebot?

Anyone can send a request that says it is Googlebot. Each one is checked the way
the crawler's maker says to: against the list of addresses the maker publishes, or
by the name its address has.

- **Verified**: it came from the maker.
- **Not from it**: the maker's own check says it didn't. These are left out until
  you choose **Fakes only** or **Every request**.
- **Can't be checked**: the maker gives no way to, its list doesn't cover that
  day, or the log has no address. These are counted.

If nearly every check fails, your log probably has the address of a proxy or load
balancer in front of the site. Set your server to log the visitor's address
instead.

## What it can't see

- **Requests that never reach your server.** If something in front of the site
  answers from its own cache, take the log from there.
- **What a crawler did with the page.** Being read isn't the same as being listed
  or quoted.
- **Crawlers that say they are a normal browser.** They look like people, and are
  dropped like people.
- **The words in an address after a `?`.** Only the names are kept, such as
  `?color=…`, because the values can hold personal details.

Single requests are kept for 90 days, and daily totals for good. You can
[change that](install.md#room-for-crawlers-requests) on your own install.
