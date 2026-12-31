---
title: Sites
description: Tell OpenOptimize which websites your workspace writes for, the parts of the web each one covers and the countries it is written for.
---

A **site** is a website your workspace writes for. Each one gets its own screens in
the menu. Owners and admins set sites up under **Settings**, in **Sites**. A site never changes who can open a
brief: that still depends on each person's role and the briefs they are given.

A site's pages are found from its sitemaps, then read, so OpenOptimize knows
what each one is about. A site can take figures from
[Google Search Console](search-console.md), and a
[WordPress connection](publish-to-wordpress.md) belongs to a site.

## Add a site

Press **Add site**, in the menu or in **Settings → Sites**. Once you have a site,
it's under the site's name in the menu. Start one of two ways:

- **From Search Console.** Choose a property your connected Google account can
  read. Its address, name and main country are filled in for you to check. If
  the property has a folder for each country, such as `/au/` and `/nz/`, you are
  offered a site for each. Its figures for the past 16 months start coming in.
- **Or any website.** Type its address, whether or not it is in Search
  Console, and choose its main country. If a connected account has a property
  for it, you can use its figures too.

![The Add a site dialog with three Search Console properties to choose from, one chosen, and its address, name and main country filled in.](./images/add-site.webp)

### Add several at once

**Add several at once**, under the list of properties, takes many in one go. It lists the properties that have no site yet.

1. Choose the properties, or **All**, and press **Next**.
2. Check each name and main country. If a property has a folder for each country, you can have a site for each. A property with the same
   address as a site you have, or as another one chosen, is left out.
3. Say whether to import their figures now. It is free, but a big site can take many hours and the rest wait their turn. If you say **Not yet**,
   [import them](search-console.md#import-figures-for-a-site) when you want them.

Each is added by itself. If one can't be, it says why and the others are still added.

### What happens next

Its pages are then found by themselves. None of this costs anything. If one of
several sites can't be added, none is, and the form says why.

To see the titles of the pages it finds, [read them](#read-a-sites-pages) next.

You can add Search Console to a site later, from the site's row. See
[Import figures for a site](search-console.md#import-figures-for-a-site).

## Change a site

Press **Edit** beside a site to change what it was given, and the rest:

- **Name.** Unique in the workspace, such as "Example AU".
- **Home page.** Such as `https://example.com/au/`.
- **Covers.** The parts of the web the site is made of, one per line, such as
  `example.com/au/` or `help.example.com`. A new site covers its address and
  everything under it, with `www.` and without. Leave it empty to cover the home
  page and everything under it.
- **Leaves out.** Parts inside what it covers that belong to no brief here,
  such as `example.com/au/careers/`.
- **Countries.** The countries the site is written for. Select more than one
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
every page could cost later, if none of them allowed a plain read: at most half
a US cent a page, and usually a tenth. Your own site almost always allows a
plain read, so it usually costs nothing.

A page that drops out of the sitemap leaves the site's count. If some sitemaps
could not be read that time, nothing is taken off: the site says so, and the
next run tries again.
Sitemaps are read at most once a day: pressing **Find pages** again the same
day uses what was read.

## Read a site's pages

Once its pages are found, press **Read pages**. OpenOptimize reads each page,
no faster than the site's rate, and keeps:

- its title, main heading and subheadings, and its text;
- every link on it, with the words it is linked by;
- a short **profile**: the phrases that name the page (its title without the
  site's title ending, its main heading, its subheadings and the words of its
  address), and the terms that set it apart from the site's other pages.

The site shows how far along the reading is, then how many pages were read,
how many couldn't be read, how many were left out and what it cost. A page is
left out when it asks not to be indexed, names another address as its
canonical, redirects elsewhere, or `robots.txt` keeps OpenOptimize out of it.
A page that redirects to another address inside the site becomes that address,
never a second page.

Reading again only fetches pages that changed. A plain read costs nothing; a
page the site turns away is read through the paid page-reading service instead,
and paid for at most once a day. A run never pays more than the most it showed
when it started; if the site has grown since, the extra pages are left unread
until the next run. Before reading starts, OpenOptimize asks first if it could
take the month over its budget. While pages are being read, finding them waits,
and the other way round. If a site turns reads away, see
[Let OpenOptimize read your site](read-your-site.md).

Most sites end every page title the same way, such as "| Example". OpenOptimize
finds that ending from the titles and leaves it off. If it guesses wrong, edit
the site and, under **Reading the site**, clear **Find the title ending from
the page titles** and type it in.

## One site or several

Sections at different addresses are separate sites. If `/au/` and `/us/` are
written for different countries, add one site for each. If one set of pages
serves several countries, add one site and select each country.

Two sites can overlap. A whole-domain site and its `/au/` section can both
exist.

## The default site

The first site you add is the default. New briefs are written for it,
including briefs made through the API, unless you choose another. In the app, pick it
under **Site** on the New brief screen. To change the site of a brief you have,
open **Links** in its brief panel and choose **Change**.

To change the default, edit another site and
select **Default site for new briefs**. If you delete the default, the oldest
site left becomes the default.

## Delete a site

Press the trash icon beside it. Its briefs stay, written for no site. Their
**Last edited** time doesn't change. A WordPress connected to the site is
disconnected; its posts stay.

## Agencies

Keep each client in a workspace of their own, and add that client's sites
there. A site is not a way to keep clients apart: everyone in a workspace sees
all of its sites.

Next: [Google Search Console](search-console.md).
