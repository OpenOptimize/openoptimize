---
title: Let OpenOptimize read your site
description: What OpenOptimize reads from your site, how it names itself, how to allow it through a firewall or bot protection, and how to block it.
---

OpenOptimize reads the pages of the sites your workspace sets up, so it knows
what each page is about and can score it. This page is for whoever looks
after the site's server, firewall or bot protection.

## What is read, and how often

- **Sitemaps and `robots.txt`**, when someone adds a site or presses **Find pages**.
  Each sitemap is read at most once a day.
- **Each page the site lists**, when someone presses **Read pages**. A page is
  read once per press, no faster than the site's rate (2 pages a second unless
  the owner changed it) and no faster than a `Crawl-delay` in `robots.txt`.
- **One page at a time**, when someone scores it or optimizes it.
- **Only what changed.** A page read before is asked for again with the
  `ETag` and `Last-Modified` it sent, so an unchanged page answers
  `304 Not Modified` and nothing more is sent.
- Plain `GET` requests only. Nothing is submitted, no form is filled in and no
  script on the page is run.

Nothing is read on a timer: every read starts when someone in the workspace
asks for it.

## How it names itself

Every read sends this user agent:

```text
OpenOptimizeBot/<version> (+https://docs.openoptimize.io/read-your-site/)
```

`<version>` is the version of OpenOptimize doing the reading, such as `1.4.0`.
A self-hosted install can add its own name at the end, such as
`OpenOptimizeBot/<version> (+https://docs.openoptimize.io/read-your-site/; Acme SEO)`,
so you can tell installs apart.

## robots.txt is followed

Unless the site's owner in OpenOptimize turns it off, every read follows the
site's `robots.txt`: the rules for `OpenOptimizeBot`, or failing that the rules
for every bot (`*`). A page it may not read is left out and shown as left out.
If `robots.txt` can't be read because the server fails (a 5xx answer or no
answer), nothing is read until it can be.

To keep OpenOptimize out of the whole site:

```text
User-agent: OpenOptimizeBot
Disallow: /
```

To keep it out of one part:

```text
User-agent: OpenOptimizeBot
Disallow: /private/
```

## Allow it through a firewall or bot protection

When a site turns reads away (`401`, `403` or `429`), **Sites**, **Pages**
and **Opportunities** tell owners and admins how many pages were turned away, and link here. So does a page that
couldn't be scored for that reason. OpenOptimize can then pay a
page-reading service to fetch those pages, which costs money, so it is better
to let the plain reads through.

Match on the user agent containing `OpenOptimizeBot`. Typical places to do it:

- **Cloudflare.** Under **Security**, **WAF**, add a custom rule: when
  *User Agent* contains `OpenOptimizeBot`, choose **Skip** and select the bot
  protection and rate limiting you use. If **Bot Fight Mode** is on, it can't
  be skipped by a rule: turn it off for the site or use **Super Bot Fight
  Mode**, which can.
- **AWS WAF, Azure Front Door, Google Cloud Armor, Akamai, Fastly.** Add a
  rule that matches the `User-Agent` header containing `OpenOptimizeBot` and
  allows the request, placed before the rules that block bots.
- **WordPress security plugins** such as Wordfence or Sucuri. Allow the
  address the reads come from, or the user agent where the plugin lets you,
  and check its rate limiting allows the site's reading rate.
- **nginx or Apache.** If the server refuses unknown user agents, add
  `OpenOptimizeBot` to the list it accepts.

A user agent can be copied by anyone, so a rule on the user agent alone lets
through anything that claims to be OpenOptimize. Where you can, add the
address the reads come from as well (see below).

## Self-hosted: give the server a fixed outgoing address

An IT team can allow a fixed IP address with far more confidence than a user
agent. If you run OpenOptimize yourself, send its outgoing traffic through one
address that doesn't change:

- **In a cloud network**, route the server's outgoing traffic through a NAT
  gateway with a static IP: an Elastic IP on AWS, a static public IP on an
  Azure NAT gateway, or a reserved address on Google Cloud NAT.
- **On a single server or VPS**, the server's own public address is usually
  fixed already. Check with your provider that it stays the same after a
  restart.
- **Behind an office or data-center firewall**, ask for the address its
  outgoing traffic uses.

Then give that address to whoever looks after the site, to add an allow rule
for it alongside the user agent.

To add your install's name to the user agent, set this in the server's
environment and restart the worker:

```bash
OPENOPTIMIZE_INSTALL_NAME="Acme SEO"
```

Letters, numbers, spaces, dots, dashes and underscores are kept; anything else
is dropped.

## What it costs

Reading your own site with plain requests costs nothing. Only a page the plain
read can't get is read through the paid page-reading service, at about a tenth
of a US cent a page and at most half a cent, and a page paid for is not paid for again for a day. Before
a site is read, OpenOptimize shows the most it could cost and, if your workspace
has a monthly budget, asks first when it could go over. What each read cost
shows on the site and in **Settings → Usage and budget**.
