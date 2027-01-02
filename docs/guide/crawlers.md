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

1. Open the site's **Crawlers** and press **Add log data**.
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

To keep the screen up to date by itself, press **Add log data**. For a site behind
Cloudflare, press [**Connect Cloudflare**](#cloudflare). For anything else, press
**Create endpoint** and choose one of these. Each file you
download has the site's address and secret in it already, so keep it to yourself.

Use **one way only** for a site. Two at once can count the same request twice.

OpenOptimize has to be at an address your server can reach. For Cloudflare that
means a public `https` address.

The dot under **Send it from your server** turns green when the first data comes.

### Cloudflare

Best for a site behind Cloudflare, as it sees pages given from a cache too. A crawler
that Cloudflare's own security rules turn away never reaches it, so it isn't counted.

OpenOptimize adds a small Worker, a script Cloudflare runs in front of your site. It
passes each request on untouched, notes the ones from crawlers and sends them after
the page has gone out, so it adds no wait.

1. Press **Add log data**, then **Connect Cloudflare**.
2. Press **Make a token in Cloudflare**. Its form opens with the permissions filled in.
   Under **Zone Resources**, choose only this site's domain. Create the token and copy it.
3. Paste it and press **Connect**.
4. If you are told to, [set the route to fail open](#set-the-route-to-fail-open).
5. Delete the token in Cloudflare. It isn't needed again.

The token is used for that one request and never stored. These are its permissions:

| Permission | What for |
| --- | --- |
| Account, Workers Scripts: Edit | Adds the Worker, and sees if another one serves the site |
| Zone, Workers Routes: Edit | Has the Worker run for the site, and sees if another one does |
| Zone, Zone: Read | Finds your domain |
| Zone, DNS: Read | Checks the site goes through Cloudflare, and that Cloudflare Pages doesn't serve it. You can leave it out |

The Worker runs on the host of the site's home page, and only on the paths the site
covers there. If the site is at both `example.com` and `www.example.com`, only the one
in the home page is counted.

Press **Connect again** after you make a new secret, or after you change
the paths the site covers. It brings the same Worker up to date and needs a new token.
Routes OpenOptimize added for what the site no longer covers are taken away once the new
ones are in.

**Before you move a site's home page to another domain**, press **Remove from Cloudflare**,
then connect again after. If you moved it already, remove it then: you can't connect the new
domain until you have. Do the same when OpenOptimize itself moves to another address.

#### If it stops

Nothing of yours is ever changed. OpenOptimize looks first, and stops when:

- **another Worker has the route,** or a route turns Workers off there. Only one Worker
  can run for a request
- **a Worker or Cloudflare Pages serves the site itself**
- **the site's DNS record is set to DNS only,** so its visits don't go through Cloudflare
- **the Worker you added by hand is there.** Remove its route, then connect
- **another OpenOptimize has the site.** If it was this one at an earlier address,
  remove it first, or delete that Worker in Cloudflare, then connect
- **the site is still connected on another domain.** Remove it there first

For the first two, use WordPress or your server's log instead. If a step fails part
way, what was added is taken away again. If that fails too, you are told what to delete.

#### Set the route to fail open

Cloudflare's free plan runs Workers for 100,000 requests a day, counting visits by people
too. Past that, **visitors get an error page** unless the route is set to fail open. Then
the site carries on without the Worker, and crawlers aren't counted until the next day.

OpenOptimize sets this when Cloudflare lets it, and tells you when it couldn't:

1. In Cloudflare, open your domain and its **Workers Routes**.
2. Edit the route that has `openoptimize-crawlers` in its Worker's name.
3. Set what happens when the request limit is passed to **Fail open**, and save.

#### Take it out again

Press **Add log data**, then **Remove from Cloudflare**, and paste a new token with the same
permissions. The Worker and its routes are deleted.

If the domain has left Cloudflare, or you deleted the Worker there yourself, press
**Forget without removing**, then **Forget connection**, instead. OpenOptimize then forgets it, with no token and nothing
changed in Cloudflare.

**Stop receiving logs**, or deleting the site or its workspace, leaves the Worker in
Cloudflare, as OpenOptimize keeps no token to remove it with. So remove it first. To do it by
hand, open **Workers & Pages** in Cloudflare and delete the Worker whose name starts with
`openoptimize-crawlers`, and its route.

#### Add it by hand

With no token, press **Create endpoint**, then **Or add it by hand**. If the site has a
Worker already, don't add this one on the same route: only one of them would run.

1. Press **Download the Worker**.
2. In Cloudflare, make a new Worker and paste the file in as its code.
3. Add a [route](https://developers.cloudflare.com/workers/configuration/routing/routes/)
   for your site, such as `www.example.com/*`.
4. [Set the route to fail open](#set-the-route-to-fail-open).

Requests wait about 10 seconds and are sent together. If OpenOptimize can't be
reached, the Worker tries once more and then lets them go.

### WordPress

Best for a WordPress site with no page cache. **A page that a cache gives out never
reaches WordPress, so the plugin can't see it.** With a page cache, use Cloudflare
or your server's log.

1. Press **Download the plugin**.
2. In WordPress, open **Plugins**, press **Add New Plugin**, then **Upload Plugin**.
3. Choose the file, install it and activate it.

Crawlers' requests are sent in the background about once a minute. If OpenOptimize
can't be reached they are kept and sent later, and WordPress tells you so.

When something in front of WordPress has the visitor's address in a header, name
that header in `wp-config.php`. Without it, real crawlers are taken for fakes and left
out. For Cloudflare:

```php
define( 'OPENOPTIMIZE_CRAWLERS_IP_HEADER', 'HTTP_CF_CONNECTING_IP' );
```

Only name a header that is always written over on the way in. Otherwise a visitor can
put any address in it and pass for a real crawler.

On a network of WordPress sites, activate it for the network. It sends every site's
requests to the one address, and those for other sites are left out there.

### Nginx or Apache

Best for a server you can sign in to. A small script follows the access log and
sends only the lines crawlers made. It needs Python 3.8 or later and nothing else.

1. Press **Download the script** and copy it to your server. It has the secret in it,
   so let only its owner read it: `chmod 600 send-crawlers.py`.
2. Run it with the path of your access log:

```bash
python3 send-crawlers.py /var/log/nginx/access.log
```

It starts from the end of the log. Add `--from-start` the first time to send what
is there already. It keeps its place, so it can be stopped and started, and it
carries on after the log is rotated. A log that is packed before the script has read
it all is missed, and it says so. Nginx's and Apache's usual settings wait a day.

If one log holds several sites, send each site's own log instead. The usual format
doesn't say which site a request was for.

#### Keep the script running

On a server with systemd, save this as
`/etc/systemd/system/openoptimize-crawlers.service`, with your own paths:

```ini
[Unit]
Description=Send crawlers' requests to OpenOptimize
After=network-online.target

[Service]
ExecStart=/usr/bin/python3 /opt/openoptimize/send-crawlers.py /var/log/nginx/access.log
Restart=on-failure
RestartSec=60

[Install]
WantedBy=multi-user.target
```

Then start it:

```bash
sudo systemctl enable --now openoptimize-crawlers
```

Or run it from cron each minute, with `--once`.

### Anything else

Send requests to the address yourself, with the secret in an `Authorization` header:

```bash
curl -X POST "https://your-install.example/api/crawler-logs/THE-ID" \
  -H "Authorization: Bearer THE-SECRET" \
  -H "Content-Type: application/x-ndjson" \
  --data-binary @requests.ndjson
```

Each line is one request, as JSON:

```json
{"id": "a1b2", "time": "2026-12-01T09:30:00Z", "host": "www.example.com", "path": "/guides/", "status": 200, "user_agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "ip": "192.0.2.10", "bytes": 5120}
```

`time`, `path`, `status` and `user_agent` are needed. Without `ip` a crawler can't
be checked. Give each request an `id` of its own when you can: one sent twice is
then counted once. Lines from an Apache or Nginx log can be sent as they are. A site
can send 120 batches a minute, so send many requests in each.

### Replace the secret

The secret only works for this site. Press **New secret** to replace it. Whatever
still sends the old one is blocked, so download its file again.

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

A gap in a line means there is no log data for that day. It doesn't mean no crawler came.
Days are in UTC and the dates end yesterday, as today isn't over. Under the lists'
buttons it says when the log starts, how many days are missing, and when the last
data was for if it has stopped.

Under the chart are these lists:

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
- **Read by AI**: how far each page of your site got with AI tools. See
  [below](#can-ai-tools-read-your-pages).
- **Not found**: addresses crawlers asked for that never worked. See
  [below](#addresses-that-were-never-there).

With a status code chosen, **Pages** counts only those answers, and the last visit
is the last one that got it.

## Can AI tools read your pages?

**Read by AI** puts each page of your site at one step:

- **Read**: an AI crawler was given the page, and how many times.
- **Request failed**: AI crawlers asked, and none got it. Look at the answer
  they were given: **403** often means a firewall or a setting that blocks AI
  crawlers.
- **Not asked for**: no AI crawler came for it on these dates. A link from a page
  they do read, and a place in your sitemap, help them find it.

Being read doesn't mean a page was used in an answer: nothing in a log shows that.
An AI tool may also know a page it never asked you for, from a search engine or a
copy. Choose **AI answers** to leave out crawlers that only collect pages to train
models.

### Did anyone come from an AI tool?

With [Google Analytics](google-analytics.md) connected, each page also has its
**Visits from AI**: those that followed a link in ChatGPT, Perplexity, Gemini, Claude,
Copilot or another AI tool. Put the list in that order, or show only pages with
visits, or without.

- A page that is read and has no visits may not be used in answers, or may be used
  without a link. Neither can be seen from here.
- The real number is higher, as many visits arrive with no source.
- A dash means the number isn't known. Google takes two or three days to finish counting.
  While days are missing or not finished, or Google left small numbers out, a page with no visits found has a dash and not 0. Choose
  **None found, not certain** to list those.
- On dates with no log, the visits are still here, and what crawlers read has a dash.
- The visits are from any AI tool, whichever crawlers you choose.
- Google Analytics counts days in its property's time zone, and this screen in UTC, so
  a visit near midnight can be on the day beside.

## Addresses that were never there

**Not found** has the addresses crawlers asked for that were answered with 404 or 410,
never worked for any crawler, and aren't pages of your site. Some are links typed
wrongly, and some are made up by an AI tool.

Beside each is the **closest page** you have, when one is close. It is the page whose
address is most like the one asked for. At least half of the words in the last part of
the two have to be the same, and any number has to match. If that is the page that was
meant, redirect the address to it on your own server.

An address that worked at any time in your log isn't here, and neither is one that was
ever redirected. If your site sends every http address on to https, that leaves out any
that was first asked for over http. Choose **404** under **Status codes** to see those
too.

## Be told when something is wrong

Once a day, alerts look at what crawlers did, up to the last whole day:

- **A crawler stopped crawling**: a search engine or AI tool that came on most days, and
  then asked for no page for 5 days. One that often skips days is given longer.
- **Crawlers get more errors**: server errors, or pages that have gone missing, at least
  twice as often as the week before.
- **An AI crawler is blocked**: at least half of what it asked for in 7 days was
  refused.
- **Crawler logs stopped arriving**: your server sent nothing from a crawler for 3 days. Files
  you add by hand don't count.

You can change each limit. A day with no log data counts as unknown, never as a day
without crawlers. An AI crawler your robots.txt keeps out never asks, so it can't be
seen as blocked.

## Ask from a script or an AI agent

All of this is in the [public API](api.md#see-what-crawlers-did), and an AI agent can
[ask for it too](api.md#use-it-from-an-ai-agent-mcp).

## Is it really Googlebot?

Anyone can send a request that says it is Googlebot. Each one is checked the way
the crawler's maker says to: against the list of addresses the maker publishes, or
by the name its address has.

- **Verified**: it came from the maker.
- **Fake**: the maker's own check says it didn't. These are left out until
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
