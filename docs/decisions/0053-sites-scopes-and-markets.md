# 0053: Sites, scopes and markets

**Status:** accepted (2026-12-20). Adds rows to the lock order of [0038](0038-workspace-score-split.md) and [0040](0040-export-and-delete-a-workspace.md); uses the address rules of [0034](0034-import-published-pages.md); the roles are those of [0051](0051-access-per-workspace.md).

## Context

Internal link suggestions, publishing to WordPress, Search Console, analytics
and later site audits all need to know which website a brief is written for,
and which pages belong to it. Each tool names a website its own way: a Search
Console property can be a whole domain or one folder such as `/us/`, an
analytics stream usually covers the whole domain, a WordPress install serves
some paths, and a help centre or CRM serves others. If any one of them defined
"the site", the others would not fit. Agencies also run one client's `/au/`,
`/us/` and help centre as separate things while they share one domain.

## Decision

- **A site is a name plus the parts of the web it covers.** Each part is a
  **scope**: a host and a path under it, such as `example.com/au/` or
  `help.example.com/`. A scope either includes pages or takes some back out,
  such as `example.com/au/careers/`. When no scope says what the site
  includes, its home page's host and path are added as one, so a site always
  covers something.
- **A site is not a domain, a property or a CMS.** Those attach to it as
  sources and connections. Two sites may overlap, such as a whole domain and
  its `/au/` section.
- **Markets, not one country.** A site has one or more markets, each a country
  and language, and exactly one is the primary market. A site whose pages
  serve several countries at the same addresses has several markets; sections
  at different addresses (`/au/`, `/us/`) are separate sites.
- **Sources are rows, not columns.** Where a site's pages are found is a
  `SiteSource` row: for now a sitemap's address or a page address pasted in,
  one row each. A crawl, Search Console and analytics are more kinds of row
  later, never more columns on the site.
- **A site is never a permission boundary.** Everyone who can see the
  workspace sees all of its sites, and a brief's site never changes who can
  read or write it. Keeping clients apart is what workspaces are for (0051).
  This is also why the free version can have as many sites as anyone wants.
- **Who changes them.** Owners and admins add, change and delete sites.
  The sites API lets members and viewers read them, and members can give a
  brief a site as they can change any brief; in the app, **Settings → Sites**
  is for owners and admins only (amended after 1.4.0, #274). Guests don't see
  them, except the site's name, its home address and its pages to link to on a brief given to them ([0122](0122-link-targets-are-made-when-asked-for.md)).
- **One default.** The first site in a workspace is its default, and once a
  workspace has a site exactly one is the default (a partial unique index
  holds it). Another site can be made the default; the default can't be
  turned off on its own. Deleting the default makes the oldest site left the
  default. Changes to a workspace's sites take turns through one advisory
  lock, so two of them never race over the default.
- **Names are unique in a workspace, whatever their case,** up to 120
  characters. A clash is refused (409).
- **Addresses are checked without looking a name up.** A scope's host must be
  a public host name: an IP address, `localhost`, a name with no dot and the
  private suffixes (`.local`, `.localhost`, `.internal`, `.home.arpa`) are
  refused, by the same name rule page imports use (`engine.fetch.private_name`).
  Host names are kept in one spelling: lower case, no final dot, international
  names in their ASCII form. The home page, sitemaps and pasted pages must be
  http or https addresses on such a host, on the standard ports, without a
  user name. Reading a page later still checks every address it fetches.
- **Reading settings are stored now and used later.** Whether `robots.txt` is
  followed (yes by default), a top rate of 2 pages a second by default (0.1 to
  10), and path patterns to read only or to skip. Skip starts with `/tag/`,
  `/author/`, `/page/` and `/category/`. Finding pages uses `robots.txt` and
  the patterns; the rate applies once pages themselves are read.
- **A brief can name a site.** `Brief.site` is optional and set to null when
  the site is deleted; that is not an edit, so **Last edited** stays. It is
  never part of the brief's build or score. A brief only points at its own
  workspace's site: another workspace's is refused (400). A duplicate keeps
  the site if it still exists, read in one statement with its folder and tags.
  A new brief that names no site is written for the default site; one sent
  with `site: null` is written for none. The public API and webhooks don't
  show or take a site yet, so a brief made through the API gets the default.
- **~~Settings is in the menu for viewers too~~**, so they can reach the sites
  they are allowed to look at. Nothing in it changes for them. Amended after
  1.4.0 (#274, decision 0038): Settings shows only sections a role can change,
  so only owners and admins see it, and Sites with it. The server still lets
  members and viewers read the sites.
- **Export and delete.** The archive holds `sites.json`, `site-scopes.json`,
  `site-markets.json` and `site-sources.json`, flat like every other table so
  a market's country and language are kept from short-key matching (0040),
  and each brief's site id in `briefs.json`. Workspace delete removes all four
  tables.
- **Lock order.** Sites and their rows come after tags and before briefs:
  workspace → job → folder → tag → site → site scopes → site markets → site
  sources → brief → … A change to a site holds the workspace, checks the
  person's role again with their membership held, takes the workspace's
  advisory lock for sites, then locks every site of the workspace in id order,
  then replaces the site's scopes, markets and sources in that order. Deleting
  a site deletes its scopes, markets and sources, then takes its briefs in id
  order and clears their site. A path that points a brief at a site holds the
  site `FOR KEY SHARE` before it locks the brief. A new brief that takes the
  default first takes the workspace's lock for sites shared, so a change that
  moves or deletes the default never leaves it with no site.

## Pages (issue #258)

- **A page belongs to the workspace, not to a site.** `Page` is a page on the
  web as seen from outside: its address and when it was first and last seen.
  Two overlapping sites share one row per page. Which pages a site lists is
  stored, as the site's own `SitePage` rows, because two overlapping sites can
  disagree: one site's sitemap may skip a section another site's lists. A run
  only ever adds or removes its own site's rows. A site's page count is its
  rows whose page has not been left out by hand.
- **A page is known by its addresses.** Each is a `PageUrl` row with a key, the
  host and path kept apart, and a kind: current, former, redirect or variant.
  Search Console, analytics and publishing each find their page through these.
  The key is the address in one spelling: no scheme, a lower-case host, no
  default port, a path of at least `/` with its query, no `#` part. It is the
  page cache's key (0034) without the scheme, so the http and https copies of
  an address are one page. An address only ever listed over http is kept as a
  variant; https wins when both are listed.
- **Finding pages reads sitemaps and nothing else.** Find pages queues a
  `discover_site_pages` job (owners and admins only). It reads `robots.txt`
  on each host the site covers, then the site's own sitemaps, or failing those
  the sitemaps `robots.txt` names, or failing those `/sitemap.xml` on the home
  page's host. Sitemap indexes are followed four deep, up to 1,000 files tried
  (read or not), and
  `.gz` files are opened up to 50 MB. One run holds at most 500,000 page
  addresses; a larger site is read up to there. A sitemap is parsed as it is
  read, never held as one tree, and one with a document type is refused, so an
  entity can't expand without end. A sitemap must be UTF-8, as sitemaps.org
  says, so that check can't be dodged with another encoding. Addresses pasted in are taken
  as they are, and a site with only pasted addresses reads nothing at all.
- **Plain reads only, cached for a day.** Every read is a plain request with
  the import's checks (0034): a public address on a standard port, connected to
  as checked, every redirect checked again. Nothing here is paid for, so it is
  not recorded in usage or checked against the budget. Each file is cached on
  disk for 24 hours: `robots.txt` as text under the `site-file` kind, a sitemap
  as the addresses it lists under `site-sitemap`, so the cache grows with the
  addresses, not the files. A failure, or a sitemap cut short by the limit, is
  not cached.
- **`robots.txt` as RFC 9309 says.** A `robots.txt` the site answers 4xx for
  allows everything. One it fails to serve (5xx, or no answer) allows nothing,
  so a site that follows `robots.txt` reads nothing that run and says why.
- **A long run stays its own.** Each file read refreshes the job's lease, so a
  run longer than the queue's stale limit is not handed to a second worker. A
  run whose job was taken back stops before its next file.
- **What is kept.** An address is kept if the site's scopes cover it, its read-only
  and skip patterns allow it and, when the site follows `robots.txt`, robots
  allows it. A pattern matches wherever it appears in the path, whole segments
  only: `/tag/` skips a section's `/au/tag/` lists too, and `/tag` skips `/tag`
  and `/tag/x` but not `/tagline`. Sitemaps `robots.txt` disallows are not read
  either.
- **Nothing is deleted.** A page a later run no longer finds leaves the site's
  list, and the page itself is kept. A run that could not read every sitemap,
  or stopped at a limit, or could not read a `robots.txt`, only adds to the list: one sitemap failing to load
  must not unlist the pages it holds. A page left out by hand stays left out.
- **The worst case is shown.** The site shows how many pages it has and what
  reading all of them would cost at most if every one needed the paid
  fallback: the count times `FIRECRAWL_USD_PER_CREDIT`. Reading itself comes
  with the next issue.
- **A brief can name its live page.** `Brief.page` is optional and set to null
  if the page is deleted. Nothing sets it yet.
- **Export and delete.** The archive adds `pages.json` and `page-urls.json`.
  Workspace delete removes both.
- **Lock order.** Pages come after site sources and before briefs: … → site
  sources → pages → page addresses → brief → … The job reads outside any
  transaction, then in one transaction holds the workspace and the job, locks
  the site, takes the workspace's advisory lock for pages (so two runs for
  overlapping sites never make the same page twice), then locks pages in id
  order and writes them.

## Consequences

- Search Console, analytics, WordPress and page reading can each attach to a
  site without changing what a site is.
- A site with overlapping scopes, or two overlapping sites, is allowed. The
  page index stores each page once for the workspace, so overlapping sites
  share their pages rather than copy them.
- Only English and the countries briefs can already target are offered as
  markets. More come with more countries and languages for briefs.
- The briefs list and the new brief screen don't show or choose a site yet;
  that comes with the work that first needs it.
