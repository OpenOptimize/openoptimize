---
title: Bing Webmaster Tools
description: Get a Bing API key, add it to OpenOptimize and import a site's Bing figures.
---

OpenOptimize can import a site's figures from Bing Webmaster Tools and show
them beside Google's.

## Get an API key

1. Sign in to [Bing Webmaster Tools](https://www.bing.com/webmasters), and add
   and verify your site if it isn't there.
2. Open **Settings**, then **API access**. The first time, accept the terms.
3. Choose **API Key**, then **Generate**, and copy the key.

One key reads every site you have verified. Bing has no read-only key, so it
could also change things at Bing. OpenOptimize only reads, stores it encrypted
and never shows it again.

## Add it and import

1. You need to be an owner or admin. Open **Settings → Integrations**, find
   **Bing Webmaster Tools** and add the key.
2. Open **Settings → Sites** and choose the site's Bing site. The best match by
   address comes first.
3. Press **Import**. It carries on by itself, then updates once a day. The site's
   **Bing** screen has the same button.

## What you get

The site's **Bing** screen has:

- **Search:** clicks and impressions over time, queries and pages, and what is
  rising or falling.
- **Beside Google:** queries one has on its first page and the other doesn't.
  A page's panel shows Bing under Google too.
- **Crawl:** pages in Bing's index, crawling and errors over time, addresses
  with problems and sitemaps.
- **Links:** pages other sites link to, and the links.

## What Bing leaves out

- Totals count all of Bing. Queries and pages count web results only, so they
  don't add up to the totals.
- Nothing can be split by country or device, and there are no AI answer
  figures.
- Bing doesn't say how far back it goes, so import early. What is imported is
  kept, even after Bing stops sending it.

## If a key stops working

The screen says so and imports stop. Generate a new key at Bing, add it, and
remove the old one. Figures already imported stay.

## Alerts

A site's alerts also say when clicks from Bing fall, and when its Bing figures
stop coming in.

The [API](api.md) and MCP server can read these figures too.
