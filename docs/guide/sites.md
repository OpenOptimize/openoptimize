---
title: Sites
description: Tell OpenOptimize which websites your workspace writes for, the parts of the web each one covers and the countries it is written for.
---

A **site** is a website your workspace writes for. Owners and admins set them
up under **Settings**, in **Sites**. Members and viewers see them there and
can't change them. A site never limits who sees which brief: everyone in the
workspace sees every site.

Nothing is read from your site yet. Sites are where finding your pages,
internal link suggestions, publishing and Search Console will attach.

## Add a site

Press **Add site** and fill in:

- **Name.** Unique in the workspace, such as "Example AU".
- **Home page.** Such as `https://example.com/au/`.
- **Covers.** The parts of the web the site is made of, one per line, such as
  `example.com/au/` or `help.example.com`. Leave it empty to cover the home
  page and everything under it.
- **Leaves out.** Parts inside what it covers that belong to no brief here,
  such as `example.com/au/careers/`.
- **Countries.** The countries the site is written for. Tick more than one
  when the same pages serve several countries, and choose the main one.
  English only for now.
- **Sitemaps** and **Pages.** Where its pages are found: sitemap addresses,
  or page addresses you paste in, one per line.

Addresses must be on the public web. An IP address, `localhost` or a name
like `intranet` or `printer.local` is refused.

Under **Reading the site** you can set how fast pages will be read (2 a
second unless you change it), whether the site's `robots.txt` is followed,
and which paths to read only or skip. A path such as `/tag/` matches wherever it
appears, so it skips `/au/tag/…` too. Tag, author, page and category lists are
skipped unless you change that.

## Find a site's pages

Press **Find pages** beside a site. OpenOptimize reads the site's sitemaps,
keeps the pages inside the site, and shows how many it found. It reads the
sitemaps you gave, or the ones the site's `robots.txt` names, or
`/sitemap.xml` on the home page's host. Page addresses you pasted in are taken
as they are, without reading anything.

Finding pages never costs anything. The site also shows the most that reading
every page could cost later, if none of them allowed a plain read: about a
tenth of a US cent a page. Your own site almost always allows a plain read, so
it usually costs nothing.

A page that drops out of the sitemap leaves the site's count. If some sitemaps
could not be read that time, nothing is taken off: the site says so, and the
next run tries again.
Sitemaps are read at most once a day: pressing **Find pages** again the same
day uses what was read.

## One site or several

Sections at different addresses are separate sites. If `/au/` and `/us/` are
written for different countries, add one site for each. If one set of pages
serves several countries, add one site and tick each country.

Two sites can overlap. A whole-domain site and its `/au/` section can both
exist.

## The default site

The first site you add is the default. New briefs are written for it,
including briefs made through the API. To change it, edit another site and
tick **Default site for new briefs**. If you delete the default, the oldest
site left becomes the default.

## Delete a site

Press the bin beside it. Its briefs stay, written for no site. Their
**Last edited** time doesn't change.

## Agencies

Keep each client in a workspace of their own, and add that client's sites
there. A site is not a way to keep clients apart: everyone in a workspace sees
all of its sites.
