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
- **Sitemaps** and **Pages.** Where its pages can be found later: sitemap
  addresses, or page addresses you paste in, one per line.

Addresses must be on the public web. An IP address, `localhost` or a name
like `intranet` or `printer.local` is refused.

Under **Reading the site** you can set how fast pages will be read (2 a
second unless you change it), whether the site's `robots.txt` is followed,
and which paths to read only or skip. Tag, author, page and category lists are
skipped unless you change that.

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
