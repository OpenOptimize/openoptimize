# 0098: One icon for each website, asked of Google by the server and kept for everyone

**Status:** accepted (2026-12-29). Refs #457.

## Context

Lists of websites are hard to scan as text. An icon beside each name helps, but something has to
fetch it. If the browser asks Google, Google learns who is looking at what. If the server asks each
website, a request can be aimed at any address, including private ones. Either way, a slow answer
must not slow a screen.

## Decision

- **The server asks Google's icon service, and only that.** One fixed address, on `t1.gstatic.com`,
  which is where the better known `google.com/s2/favicons` sends every request on to. A website's
  host is only ever a value in that address. We never connect to the website, and redirects are not
  followed. The request says nothing about the person or the install.
- **Nobody can name a website to look up.** Three routes give icons, for a brief, for a share link's
  brief and for the workspace's sites. Each works out the hosts itself, from pages the brief found,
  read or saw cited, or from the sites' home pages. Hosts are checked as a site's own are: public
  names only, never an IP address. A brief can have 200, and a workspace 1,000 new lookups an hour.
- **A share link gives away no more than it shows.** It leaves out the sites of pages found but not yet
  chosen from, which its reader never sees. It has a limit of its own, 600 requests a minute, so
  asking for icons never uses up the link's reads.
- **The worker does the asking.** The route answers from Postgres, queues what is missing and says
  whether more may be coming, for up to two minutes. The screen asks again until it says no. A short timeout in the request was the other choice, but a page holds
  dozens of sites and the web process has few threads: a slow Google would have stopped the whole
  app. Lookups have a worker thread of their own (`WORKER_ICON_THREADS`), so they neither wait for a
  brief build nor hold one up. Each has five seconds from start to finish, however slowly the
  answer comes, and 100 KB.
- **What is kept is a PNG we drew.** The bytes must begin as a PNG, ICO, JPEG, GIF or WebP does, and
  are then opened as that and drawn again at 64 px. SVG is never taken. So one type is served, and
  nothing hidden in a file survives.
- **"No icon" is an answer too.** Google says it with a 404, sometimes with a picture of a globe in
  it, which is not kept. It is asked again after 7 days, and an icon after 30. A failed lookup
  changes nothing and is tried again after half an hour. A site nobody looks at for 180 days goes.
- **One table for the install, with no workspace.** `sites_siteicon` is the second table without
  one, after the share link counts (0031). An icon is public and the same for everyone, and each
  website is asked about once. The table does not say who asked. The job that asked is the
  workspace's own, as all jobs are.
- **An icon's address is a random key, open to anyone who has it.** A share link's reader has no
  session, and browsers can keep it for a year. The key changes when the picture does. It is only
  given to someone whose own brief or site lists the website.
- **`OPENOPTIMIZE_SITE_ICONS=0` turns it off.** Nothing is asked, and nothing kept is served. Every
  website shows two letters of its name, as one with no icon does.

## Consequences

- **What the shared table can give away.** Someone who lists a website in a brief of their own, and
  gets its icon at once rather than seconds later, can tell that someone on the install listed it
  in the last 180 days. Not who, when, or why. To find out they must first get the website into a
  brief or add it as a site. An install where even that matters can turn icons off.
- Google sees the hosts, from the server's address, and could guess what the install works on. This is
  on unless turned off, so the install guide says so.
- An icon's address keeps working after a share link ends. It shows a public picture and nothing else.
- The icon service is not a documented API and could change. Then every site shows letters.
- A new icon can take a month to show.
