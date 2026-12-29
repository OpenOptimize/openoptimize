# 0096: A site starts from a property or an address

**Status:** accepted (2026-12-29). Changes how a site is made in
[0053](0053-sites-scopes-and-markets.md). What a site is stays the same.

## Context

Adding a site was one form of twelve fields, most with a good default. Search Console was
connected to it afterwards, and its pages looked for after that.

## Decision

- **Three things are asked for**: the address, a name and the main country. Everything else
  keeps its default and is changed under **Edit**.
- **A property fills those in.** The address is the host with the most clicks over the past 90
  days, as a domain property holds every subdomain. The country is where most clicks come
  from, or the one its folder is for.
- **Two or more country folders are offered as a site each.** A folder counts when it is a
  country the app has, such as `/au/`, `/uk/` or `/en-nz/`. They share the one property and
  its one import: a site counts only the pages it covers ([0071](0071-search-console-figures.md)).
- **A new site covers its address with www and without**, as one usually leads to the other
  and nobody should have to know which.
- **All of them are made or none is**, with the property, its 16-month import and the search for
  pages, in one transaction. Google is asked before it begins.
- **Pages are found and never read.** Reading can cost money, so someone asks for it.
- **`POST /api/new-sites` is its own address**, for the screen only. `POST /api/sites` still
  takes everything a site can hold.

## Consequences

Someone who wants an unusual scope adds the site and then edits it. By then its pages may have
been looked for once, which is free, and looking again puts the list right.
