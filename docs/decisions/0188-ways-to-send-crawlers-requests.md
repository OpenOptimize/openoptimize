# 0188: A Worker, a plugin and a script, given out with a site's details in them

**Status:** accepted (2026-12-31, issue #517). Follows [0185](0185-taking-in-what-crawlers-ask-for.md).

## Context

A site's crawler requests have to be sent from its server or what is in front of it. Most people who want the figures won't write that themselves. Whatever they install is on the way to every page of their site, so it must never slow it or break it, and nothing about people should leave.

## Decision

- **Three files, kept in `backend/crawlers/data/senders` as they run:** a Cloudflare Worker, a WordPress plugin, and a Python script that follows a log. The app puts the site's address and secret in as it is downloaded, so there is nothing to set up after. Only owners and admins can download one.
- **The crawlers they look for come from this app's own list,** as one pattern that means the same in all three languages. Tests run each against the app's own answer. A crawler added later is seen by an older file only if its name says "bot", "crawler" or "spider", so the file is worth downloading again after a big update.
- **Many requests in each batch.** A batch for each request would soon pass a site's 120 a minute.
- **The Worker** hands back the page before anything else, and lets Cloudflare ask the site directly should it fail (`passThroughOnException`). When the site can't be reached for a form or the like, it answers 502, as a body that has been used can't be sent again. It collects requests in its memory for 10 seconds and sends them with `waitUntil`, which Cloudflare stops after [30 seconds](https://developers.cloudflare.com/workers/runtime-apis/context/), so it tries again only once. Requests can be lost when OpenOptimize is down or Cloudflare clears the Worker's memory. A very busy site's Workers run in many places at once, each with its own batches, and those past 120 a minute are lost as well. Its Queues would be surer, but have to be set up and paid for.
- **The plugin** writes a row once the page has gone out, where the server can do that, and sends the rows from WordPress's own background tasks. A row is deleted only once it has been taken. At most 20,000 wait. In a network of sites they share one table, as they share the plugin's files.
- **The script** sends the lines as the log has them. The app then tells a repeat by what the line says, so adding the same log by hand counts nothing twice. As two alike in one second are told apart by being in one batch, a batch never ends part way through a second. It moves on only once a batch is taken. It knows a log by its first line, so it finds its place again after the log was moved, or copied and emptied. It sends every log since that isn't packed.
- **The secret goes to its own address only.** None of them follows a redirect, and a batch counts as taken only when the answer is this app's. A sign-in page in front of it answers 200 as well.
- **Anyone can say they are a crawler,** so what they send has limits in each: the length of a user agent and an address, and the size of a batch. The plugin and the script halve one that is still too big for something on the way, until it goes.
- **The Worker and the plugin name each request,** as many short batches can't be told apart by their contents. Using two ways for one site would count twice, and the screen and the guide say to use one.
- **The plugin is MIT, as everything here is.** WordPress's rules for its directory [allow any license that works with the GPL](https://developer.wordpress.org/plugins/wordpress-org/detailed-plugin-guidelines/), and the FSF [lists this one as such](https://www.gnu.org/licenses/license-list.html#Expat). Nothing is copied from WordPress or another plugin. WordPress takes the view that a plugin in use [falls under its own license](https://wordpress.org/about/license/) as well. MIT permits that, and it doesn't change the terms of the files here. It isn't in the directory, which would be its own decision.

## Consequences

- A page a cache gives out never reaches WordPress, so the plugin can't see it. The screen says so before the download.
- On Cloudflare's free plan every visit counts toward [100,000 requests a day](https://developers.cloudflare.com/workers/platform/limits/), which a busy site passes. The guide says to have the route fail open.
- The plugin has been run in WordPress 7.2 with PHP 8.3, sending to a stand-in. The Worker has been run only against a stand-in, in Node. How it does in Cloudflare's own network can only be seen with a real account.
