# Changelog

What changed in each release, newest first. Versions follow
[semantic versioning](https://semver.org): a change that needs you to do
something when upgrading raises the first number.

Two numbers move on their own and are listed with each release, because they
decide what a brief and a score mean:

- the **builder** version, which chooses a brief's terms and ranges;
- the **scorer** version, which turns a draft into a score.

A brief keeps the builder version it was built with until you rebuild it.

## Unreleased

- **Lists, dialogs and the editor fit a phone.** Every button and score in Briefs, My briefs, People and API and webhooks is in reach, page lists and the editor have more room,
  date pickers stay on screen, and closing a dialog returns you to the button that opened it (decision 0241).
- **Connect Cloudflare.** Paste a Cloudflare token and OpenOptimize adds the Worker that counts crawlers, and its route, to your site. The token is used once
  and never stored, and a Worker or route of yours is never changed (decision 0240).
- **Reports in the API and for AI agents.** Read a site's reports and list its shared links through the API and the MCP server. See [the guide](docs/guide/api.md#read-a-report-you-built) and decision 0236.
- **Put your name, logo and color on what you share.** Set them in **Settings**, **Branding**, and they are on every link to a site's figures and every report. A color too faint to read is
  made darker or lighter where it needs to be. See [the guide](docs/guide/share-figures.md#add-your-own-name-logo-and-color) and decision 0235.
- **Email a report on a schedule.** A live report's link can go to up to 10 people every week or month. The email holds the link and none of the figures, and each person can stop theirs.
  Needs mail settings. See [the guide](docs/guide/share-figures.md#email-it-on-a-schedule) and decision 0234.
- **Build a report on a site.** Put headline figures, a chart, top lists, what rose and fell, what was published and your own notes in any order. Its figures can follow the dates, or
  stay as they were. Send it as a link, or print it to PDF. For owners and admins. See [the guide](docs/guide/share-figures.md#build-a-report) and decision 0233.
- **Send a client a link to a site's figures.** You choose the lists, figures, dates and filters, and can add a password and an end date. No account is needed, and nothing you
  didn't choose is sent. **Shared links** now lists every link with who made it and when it was last opened. For owners and admins. See
  [the guide](docs/guide/share-figures.md#send-a-link) and decision 0232.
- **Export every Sites list to Excel or CSV**: Search Console's five tables, Pages, Opportunities, Content ideas and one page's queries. Every row that matches is there, with the
  dates, the comparison, your filters and what is missing. CSV files now say this under the rows, after an empty line. Text that a spreadsheet would run as a formula
  can't (decision 0231).
- Dates that Search Console figures never came in for are shown as not known, instead of as 0, on the
  Search Console, Pages and Opportunities screens and in their files.
- **Read Google Analytics through the API and MCP server.** Visits by date, channel, source, AI tool, landing page, country, device or key event, and
  missing pages people land on, with what the figures leave out (decision 0148).
- **Alerts can look at Google Analytics.** Visits or key events that fell, tracking that stopped, and figures that stopped coming in (decision 0147).
- **Find missing pages people land on.** **Analytics** has **Pages not found**: addresses your site has no page at, where people came from, which ones an
  AI tool likely made up, and the closest page you do have. Export them to start a list of redirects. It goes by the page's title, and you can say what
  yours says (decision 0146).
- **Reports: filters.** Choose which rows a report lists by words, address, clicks, impressions, CTR or position, as on the other site screens (decision 0159). Reports
  that go back over months also open sooner on a large site.
- **Search reports in the API and MCP server.** List a site's reports and run any of them with the same figures, reasons and notes as the app, with
  `GET /api/v1/sites/{id}/reports`, or `list_reports` and `run_report` from an AI agent (decision 0158). A new guide page explains
  the reports.
- **Reports: Rank tracking.** Follow searches for the whole site or for one page, and see where you come for them each day, going back over everything stored.
  Target keywords are followed by default. Positions are Search Console's averages, not live checks (decision 0157).
- **Reports: Days and weekdays, and Pages by month.** See every day on a calendar, and which days of the week each page does best on. See each page in every
  month, shaded against its own best (decisions 0155 and 0156).
- **Reports: Searches by position.** See how many searches your site appears for in each group of positions, for every 28 days or week stored
  (decision 0154).
- **Reports: Rising pages, Steady pages, New and lost searches, and New and lost pages.** See which pages are well up on the months before, which
  have stayed level for six months, and what your site has started or stopped appearing for (decision 0153).
- **Reports: Pages competing for one search** lists searches where Google keeps changing which of your pages it puts first, with the clicks at
  stake and the page that led each day. It leaves out those that do no harm, and says why (decision 0152).
- **Reports: Low CTR for its position** lists searches clicked far less than your site's others at the same position. **Pages losing clicks** sets each page
  beside its own best 28 days, and leaves out those that are no lower than at this time last year (decision 0151).
- **Reports**: a new screen for each site, with a card for each report. The first is **Close to the top**: searches at positions 4 to 20, and
  the clicks each could add, worked out from how often people click on your own site. Change a report's settings, save it under a name, and see
  how it was worked out. For owners and admins (decision 0150).
- **The API and AI agents can read what changed on a site.** Notes, sent pages, Google's updates, page changes, SEO tests and moved pages, each with what to know before using it. There are seven new
  endpoints under `/api/v1/sites/{id}/` and seven new tools for agents. See [the guide](docs/guide/api.md#read-what-changed) and decision 0175.
- **A page that moves keeps its history.** When a page redirects to a new address, or you say it moved, the old and new addresses are one page everywhere figures are shown. **Changes → Moved pages** lists them, joins one or
  a pasted list, and undoes any of them, redirects from before this too. Two you separate stay apart, whatever the redirect says (decision 0174).
- **Test what a change does.** Pick the pages you changed and the day, and **Changes → SEO tests** compares their clicks before and after with similar pages on your site that didn't change. It gives a range, not one
  figure, and says when it is too early or there is too little data. After updating a live page from OpenOptimize you can start one in a click, with its content score before and after (decision 0173).
- **See how your pages change.** Each read of a site is compared with the last: titles, descriptions, headings, text, links, canonicals, robots rules, status and redirects. **Changes → Page changes** shows what was
  there and what is there now. Sites are read again every week from the next time you read their pages, for free and at their own reading speed, until you turn it off (decision 0172).
- **See what Google's search updates did to your site.** Each is marked on every chart, and **Changes → Google updates** says whether clicks changed by more than they ordinarily do, with the pages and
  searches that moved most. It says so when it is too early or there is too little data to tell. Your server reads Google's public list every six hours; `OPENOPTIMIZE_SEARCH_UPDATES=0` turns that
  off (decision 0171).
- **Crawlers**: see which search engines and AI tools read a site, which pages they asked for and which they haven't, and what your server gave them. Each request is
  checked against the crawler's maker, so fakes are left out. Add a log file, or keep it up to date with a Cloudflare
  Worker, a WordPress plugin or a script that follows your server's log. Each comes with your site's details filled in (decisions 0187 and 0188).
- See which pages AI crawlers were given, were turned away from, or never asked for (decision 0189). With Google Analytics connected, see which of
  them people came to from an AI tool (decision 0193).
- See the addresses crawlers asked for that were never there, with the closest page you have (decision 0190).
- The public API and the MCP server can say what crawlers did on a site (decision 0191).
- Alerts say when a crawler stopped coming, crawlers get more errors, an AI crawler is turned away, or a site's log
  stopped arriving (decision 0192).
- **What crawlers ask for can be taken in.** Each site can have an address and secret that a server sends its crawler requests to. People's visits are dropped
  as they arrive, and IP addresses are dropped once a crawler is checked (decisions 0185 and 0186).
- **See visits from AI tools.** **Analytics** has a list of the visits that came from links in ChatGPT, Perplexity, Gemini, Claude, Copilot and other AI
  tools. Press one to see its landing pages and its days, or see them all together. Many such visits arrive with no source, and the screen says so
  (decision 0145).
- **See visits beside search.** With Google Analytics connected, **Pages** has columns for sessions, key events and revenue, and a page's panel shows its
  visits under its searches. On **Search Console**, press **Google Analytics** to put a second chart under the first, on the same days (decision 0144).
- **See Google Analytics for a site.** Its menu has **Analytics**: sessions, new people, engagement, key events and revenue over time, by channel, source,
  landing page, country, device, key event or date. Press a row to see only that. A landing page shows where its visits came from, and leads to its brief
  (decision 0143).
- **Alerts for internal links:** new broken links, and pages that lost every link to them (decision 0209).
- **Internal links in the public API and the MCP server**, read only: the report, a page's links and the pages that should link to it (decision 0206).
- **Pages that should link here**, in the editor's Links view and in a page's panel: pages that already use the title or keyword and don't link to it,
  with the sentence and the words to link. No content score changes. Scorer 0.12.0 (decision 0208).
- **A page's panel shows its internal links:** the pages that link to it, what it links to, the words used, and which of those links are broken
  or go through a redirect (decision 0207).
- **Reports now has Internal links:** pages nothing links to in its text, pages with few links that Google shows, broken links and links through a
  redirect, pages far from the home page, and the words used to link to each page (decision 0206).
- **Google Analytics keeps itself up to date.** New days come in every six hours, and days Google can still change are read again. Turn it off for a
  property under **Analytics** on a site's row. The row says when figures stop coming in, and what to do. What was imported is kept until you delete it by
  name in Settings → Sites (decision 0142).
- **Import Google Analytics.** Connect it in Settings → Integrations, then press **Analytics** on a site's row in Settings → Sites and choose its
  properties. Visits, engagement, key events and revenue come in for every day Google has, by landing page, channel, source, country and device. If you
  made your own Google keys, turn on the Google Analytics Data API and Admin API and add the `analytics.readonly` scope first. A busy site with 5,000
  pages can need about 8.5 GB for three years (decision 0141).
- **Connect several Google accounts for Search Console.** If one stops working, or can't see a property any more, another that can
  takes over by itself, so imports carry on when someone leaves. Settings → Integrations shows each account's address, and
  says who takes over before you disconnect one. Accounts you have connected keep working, and show their address once you
  reconnect them. OpenOptimize now also asks Google for the account's email address, so if you made your own Google keys, add
  the `openid` and `userinfo.email` scopes under **Data access** (decision 0140).
- **Groups, branded and anonymized queries in the API and MCP.** Read a site's groups and how each did, compare branded searches with the rest, and see how much
  Google anonymizes. Questions to Search Console can name a group and join conditions with "or" (decision 0166).
- **Get groups suggested.** **Groups** suggests page groups from a site's folders and keyword groups from searches that share words and pages. Look at what
  each finds before you save it (decision 0165).
- **Follow parts of a site as groups.** A site has a new screen, **Groups**. Group pages by folder, by brief tag or by any rule on their URLs, and searches
  by their words, or choose them by hand. New pages and searches join by themselves. Each group has its figures, its trend and what in it is rising and
  falling. Any group, or every group marked as a priority, is also a filter on Pages, Opportunities and Search Console (decision 0164).
- **See how much Google anonymizes.** Search Console has an **Anonymized** list: the share of clicks and impressions from searches Google counts but doesn't name,
  over time and by page. Days that aren't fully imported are left out and never counted as anonymized (decision 0163).
- **Tell branded searches from the rest.** Search Console has a **Branded** list. Add the names people use for a site, see which searches they find
  before you save, and compare your split with Google's own. Misspellings of longer names count too. **Branded** and **Not branded** are filters on Search
  Console, Pages and Opportunities (decision 0162).
- **Save filters and use them again.** Save the filters in use under a name, keep them to yourself or share them with the workspace. A pasted list can now
  have thousands of lines and still be linked to. Shared filters are in the workspace's export (decision 0161).
- **Alerts for each site.** Each time new Search Console figures come in, eight checks look for clicks or impressions that fell, pages losing clicks or no longer shown, pages
  rising, searches that left or reached the top 10, and figures that stopped coming in. **Alerts** in the site's menu shows what changed, day by day, with the pages or
  searches behind it and what to do next. Resolve, snooze or dismiss each one, and choose the checks and their limits for each site. For owners and admins. A worker thread is
  kept for the checks, which `WORKER_ALERT_THREADS` changes (decisions 0210 to 0212).
- **Set up your own alerts.** Pick clicks, impressions, CTR or position, some pages, searches, countries or devices, and a change or a limit. Before you save, it shows how
  often it would have told you in the last 90 days (decision 0213).
- **Get alerts by email, Slack or webhook**, for one site or all of them: right away, daily or weekly. What is new comes in one message that says how to stop it. Slack addresses
  are kept encrypted (decision 0214).
- **A slow webhook no longer holds up new briefs.** Webhooks are sent by a worker thread of their own (`WORKER_WEBHOOK_THREADS`), and more forms of private address are refused (decision 0214).
- **A weekly summary** of one site or all of them, in the same places: clicks against the week before, what rose and fell, open alerts and what you published (decision 0215).
- **Read alerts from the API and an AI agent.** `GET /api/v1/alerts` and the MCP tools `list_alerts` and `get_alert` give what changed, what is behind it and what a list leaves out (decision 0216).
- **Read several sites at once through the API and the MCP server**: how each did, group totals, what needs attention, what rose and fell across them, and site
  moves. Every answer says in words what it leaves out. See [the guide](docs/guide/api.md#compare-several-sites) and decision 0227.
- **Overview has one chart, and you choose what is on it.** Clicks, impressions, CTR and position share a chart, each on its own scale. **Customize** picks which boxes
  show and their order, for you only. See [the guide](docs/guide/overview.md#overview) and decision 0226.
- **See what rose and fell across all your sites**, or a group of them: searches and pages, with each site's part. **Competing** shows searches where two of your sites are in
  each other's way. See [the guide](docs/guide/overview.md#across-several-sites) and decision 0225.
- **See how a move to a new address went.** Say which site took over and when, and both are on one chart with their total. Each old page is matched to its new one by redirect or
  address, and those that haven't come across are listed. See [the guide](docs/guide/overview.md#when-a-site-moves) and decision 0224.
- **Add many sites at once** from the Search Console properties you have connected. Names and main countries are filled in for you to check, and it asks before
  importing figures, as that can take hours. See [the guide](docs/guide/sites.md#add-several-at-once) and decision 0223.
- **What needs attention, at the top of All sites.** Sites whose figures stopped coming in, then those that lost most clicks, each with why in one line and
  the page that lost most. A fall that also came last year is left out. See [the guide](docs/guide/overview.md#needs-attention) and decision 0222.
- **Groups of sites.** Put sites together by client, brand or anything else, for yourself or shared with the workspace. Each group has one total and one
  chart, which counts no page twice and says which sites are left out and why. See [the guide](docs/guide/overview.md#groups) and decision 0221.
- **History marks the version you sent to WordPress**, exactly as it was sent (decision 0132).
- **Reading a site now notes where on each page its links are, and checks where they lead.** Links in the text are told from menus, footers
  and sidebars, and linked addresses that nothing else read are asked for, free, to find redirects and missing pages. The next read of each
  site reads every page in full once. See decision 0205.
- **Reports**: a new screen for each site, with a card for each report. The first is **Close to the top**: searches at positions 4 to 20, and
  the clicks each could add, worked out from how often people click on your own site. Change a report's settings, save it under a name, and see
  how it was worked out. For owners and admins (decision 0150).
- **Alerts.** Checks look at a site's figures, links and pages for problems and good news, and keep an alert for as long as each
  lasts. A worker thread is kept for them, which `WORKER_ALERT_THREADS` changes (decision 0210).
- **History marks the version you sent to WordPress**, exactly as it was sent (decision 0132).
- **Copy or download any chart as a picture.** Four shapes, three styles, light or dark, with the dates, the comparison and the site's icon. The site can be hidden.
  A small "Made with OpenOptimize" mark is on by default and has its own switch. Pictures are made in your browser and nothing is sent anywhere. See
  [the guide](docs/guide/share-figures.md#copy-a-chart-as-a-picture) and decision 0230.
- **See what changed on every chart.** Write a note for a day or several, about the whole site or some pages, and it is marked on the site's charts. Pages published or updated on
  WordPress from here mark themselves, the earlier ones too. **Changes**, under the site's name in the menu, lists them all. See [the guide](docs/guide/changes.md) and decision 0170.
- **Better filters on Search Console, Pages and Opportunities.** Join filters with "all of these" or "any of these", and put some in a group. Filter by
  query, URL, country, device or figures, by how text starts or ends, by a pasted list, or by a regular expression like the ones Search Console takes.
  One press finds questions, long searches, buying words, comparisons, "near me" and positions 4 to 20. On Search Console, filters
  now change the chart and every list, not only the table. Links to filtered lists from before still open (decision 0160).
- **See what changed between versions.** Open one in History to see what it added and removed, or what has changed in the draft since. When someone else saves
  first, the bar shows what differs between your copy and theirs (decision 0131).
- **What you type is no longer lost when someone else saves first.** It is kept in History as your unsaved copy. While a draft can't be saved, the browser keeps
  what you typed and offers it back when you open the brief again (decision 0130).
- **History**: press **Saved** in the editor to read earlier versions of a draft, name one, and put one back. You choose what comes back, your current draft is
  kept first, and the restore can be undone. For owners, admins and members (decision 0129).
- A Bing screen for each site: clicks, impressions and CTR over time beside an earlier period,
  and the queries and pages Bing listed, with what is rising and falling.
- Bing's crawling of a site over time, the addresses it had trouble with, and the pages other
  sites link to, on the Bing screen.
- Bing beside Google: a page's panel shows both, and a short report lists the queries one of
  them has on its first page and the other doesn't.
- The public API and MCP server read a site's Bing figures, and the guide says how to get a
  key.
- Alerts for Bing: clicks fell, and figures stopped coming in.
- **Bring in Bing Webmaster Tools.** Add an API key under Settings, then Integrations, and choose each site's Bing site under Sites. Clicks,
  impressions, searches, pages, crawling and links are imported, kept for good and brought up to date every day. It has not yet been run
  against a real Bing account (decision 0180).
- **Earlier versions of each draft are now kept**, so no save can lose more than about two sentences of saved writing. They are in the workspace's
  export. Text written through share links can fill at most 250 MB of history for each brief,
  which `OPENOPTIMIZE_MAX_LINK_HISTORY_MB_PER_BRIEF` changes (decision 0128).
- **Google can be asked whether each page of a site is in its index**, in turn, within what Google allows each Search Console property. Pages with clicks and new pages
  go first. Every change is kept with its date, and so is Google's last answer in full. It is off until someone starts it for a site. New worker thread: `WORKER_INSPECT_THREADS` (decision 0195).
- **Alerts for indexing and Core Web Vitals:** pages that dropped out of Google, new pages it hasn't indexed, too few pages in its index, and a site or pages that no
  longer pass Core Web Vitals. Each has limits of its own for each site (decision 0201).
- **Indexing, sitemaps and Core Web Vitals can be read through the API and by AI agents**, with what each answer leaves out in words. Only an owner's or admin's
  token can, and nothing is asked of Google (decision 0200).
- **Core Web Vitals**, a new screen under a site: how fast people using Chrome found the site and each page, on phones and on computers, over time, and the share of
  clicks that go to pages that pass. A page Google has no figures for says so. It is off until someone starts it, and needs a free Google key,
  `GOOGLE_CRUX_API_KEY`. New worker thread: `WORKER_VITALS_THREADS` (decision 0199).
- **Indexing lists the sitemaps Search Console knows of**, with Google's errors and warnings, and how many of the pages in each are indexed. Each file is read once
  a day while checking is on (decision 0198).
- **Indexing shows what needs attention**: pages that dropped out of Google's index, new ones not in it after 14 days, pages in the sitemap that aren't indexed or
  with clicks but not in it, pages Google picked another address for, and pages not crawled for 90 days. A site's sitemap is noted the next time its pages are found.
- **Indexing**, a new screen under a site: how many pages Google has indexed over time, its reasons for the rest with what each means, and every page with its last crawl,
  the address Google shows and its rich results. Open a page for its history. **Check now** asks about the pages you choose, and shows what is left of today's allowance. For
  owners and admins (decision 0196).
- **All sites shows every site side by side.** Each has its clicks, impressions, CTR, position, the change from the dates before and a small
  chart, in a table or as cards. Sort by clicks, biggest fall or name, search, choose any dates, and pin or hide sites for yourself. All sites
  share the same dates, and a change is only shown when every day of both is there, so a stopped import never looks like a fall. The worker adds up each
  site's days ahead of time, so a hundred sites open quickly. **Opportunities** and **Pages** are no longer columns here: each site's own screens have them. See
  [the guide](docs/guide/overview.md#all-sites) and decision 0220.

## 1.9.0

**Before you upgrade:** take a database backup, as always. There is nothing else to do.

**If you send drafts to WordPress with a script:** a first send can now stop and ask when the page may be on the site
already, and changing the slug of a live post is asked about once. The two new answers are described below.

**Terms and content scores do not change.** Builder 0.21.0, scorer 0.11.0.

- **American spelling.** The app, the user guide and these notes now use American spelling. Stored and public names,
  such as API fields and page addresses, are unchanged.
- **Link a draft to your other pages.** Choose **Links** in the brief panel to see which pages of the brief's site the draft could link to, with the words
  and the sentence for each. Add a link with one press, undo it, or skip the page.
  Select words in the draft to link them to any page that has been read. The toolbar's **Link** finds pages by title too. No AI is used, and a link never changes a score.
  Choose the site when you make a brief, or from **Links**. There you can also say which live page the draft is for, so it isn't suggested. See
  [the guide](docs/guide/write.md#link-to-your-other-pages) and decisions 0121 to 0126.
  Guests and share links can read the site's name and those pages' titles for the briefs they have. Search Console figures stay with owners and admins.
- **Internal links through the API and MCP.** List the pages a draft could link to with the words, the sentence and the reason for each, link to one, or skip
  it. An AI agent can do the same with `get_links`, `add_link` and `skip_link`. See [the guide](docs/guide/api.md#link-a-draft-to-your-other-pages).
- **Update the live page instead of making a second post.** When a draft came from a page on your WordPress site, or a post there already has its slug,
  **Send to WordPress** shows that post and asks whether to update it or send a new draft. In **Publishing** you can also choose **Update an existing post** and find it by address or title.
  It says what would be replaced, and if the page's address or status would change. If the site can't be checked, you choose whether to send a new draft or try again.
  The API and MCP stop with a new `exists` or `unchecked` conflict, and take `as_new` on a first send. A script that changes the slug of a live
  post is now asked first, with the old and new address, even if it sent `live`. See [the guide](docs/guide/publish-to-wordpress.md#if-the-page-is-already-on-your-site) and decision 0127.
- **Social sharing** in **Publishing** sets the title, description and image people see when a page is shared,
  with a preview. Left blank, they use the SEO title, meta description and featured image. They go with the
  exports, the API and the MCP server, and to WordPress through Yoast SEO, Rank Math, All in One SEO or SEOPress.
  The SEO Framework can't take them from outside, so the send window says so and has buttons to copy the text
  (decision 0120).
- Importing a page brings its social title and description when they differ from its SEO title and meta description.
- The HTML download asks X for a large image when the page has one.
- Moving to a field low in **Publishing**, or in any other scrolling panel, no longer shifts the whole app up.

## 1.8.0

**Before you upgrade:** take a database backup, as always. If you have imported Search Console, the first
run after upgrading fills in the new splits in the background. That can take many hours, and a busy site
needs nearly twice the room. Icons for your sites and the websites a brief lists now come from Google, fetched
by your server; set `OPENOPTIMIZE_SITE_ICONS=0` to turn that off.

**Terms and content scores do not change.** Builder 0.21.0, scorer 0.10.0. Choose **Rebuild brief** in an
older brief's **More** menu to see the words it left out and the exact AI answers behind its facts.

### Sites

**Opportunities**, **Search Console** and the figures on **Overview** and **Pages** are for owners and admins.

- **See how a site is doing at a glance.** A site opens on **Overview**: clicks, impressions, CTR and position, each with its own
  chart beside the dates before, then the pages to work on, top queries, and pages gaining and losing clicks. Every
  part leads to the screen it came from. **All sites** shows each site's clicks, opportunities and import. See decision 0116.
- **See what to work on next.** Each site has an **Opportunities** screen: pages losing clicks, and pages close to the top,
  with why each is there and, once there's enough data, an estimate of the clicks it could bring. Build briefs for
  several at once with the cost shown first, assign them to a guest writer, or dismiss them. The limits can be changed for each site.
  See decision 0114.
- **Find ideas for new pages.** **Content ideas**, in **Opportunities**, lists the queries Google shows your site for below
  position 20 that none of your pages is about. Build a brief for one or several, with the cost shown first, or
  dismiss them. See decision 0115.
- **See every page of your site and how it's doing.** Each site has its own place in the menu, with a list
  of its pages: clicks, impressions, CTR, position and queries, each beside the dates before. Search it,
  sort it, filter it by any figure and export it. **Optimize** builds a brief for a page and brings the
  live page in to edit; **Continue** opens the one it has. Works without Search Console too, without
  the figures. See decision 0110.
- **Give each page a target keyword.** It's suggested from the page's own searches, and you can pick another or
  type your own. Yours is never changed for you. Pages that share a keyword are flagged, and **Optimize**
  starts from it. See decision 0111.
- **See how well your live pages cover their keywords.** Score one page, several, or every page not scored yet,
  from **Pages**. The cost is shown first, it runs in the background and you can stop it. No drafts are made,
  and optimizing a page later uses the brief already paid for. `WORKER_SCORE_THREADS` sets how many
  sites are scored at once. See decision 0112.
- **Look through your Search Console figures here.** Each site has a **Search Console** screen laid out like
  Google's: one chart over queries, pages, countries, devices or dates, for web, image, video, news, Discover and
  Google News, with multimodal and generative AI where Google has them. Compare dates as far back as you've imported,
  filter by country and device, see what is growing or declining, and start on a page from its query or page
  row. Pages can now show 16 months too, or no comparison. See decision 0113.
- **Choose any dates.** The dates on **Overview**, **Pages** and **Search Console** open a calendar that shows which days
  have figures. Pick from ten ranges or any two days, and compare with the period before, last year or
  dates of your own. See decision 0118.
- **Page titles and single scores in the page lists.** When a site's pages haven't been read, **Pages** and
  **Opportunities** offer to read them there, so their titles show. **Titles** switches between titles and addresses. A dial in
  the **Content score** column scores that page alone, with the cost shown first. Your own sites have their icons in the menu
  and **All sites**.
- **Know when your site turns OpenOptimize away.** A page that couldn't be scored says so, with a link to how to let it in.
  Owners and admins also see it on **Pages** and **Opportunities**, with the count.
- **Adding a site takes a minute.** Choose a Search Console property and the name, address and main country
  are filled in, with a site for each country folder if it has them. The past 16 months of figures come in by
  themselves. Or type any address, even one you have no Google access to, and its pages come in without
  figures. Neither costs anything. Sitemaps, reading speed and the rest are under **Edit**. See decision 0096.
- **Settings has an Integrations section.** Google Search Console and WordPress are signed in to in one
  place, in place of Publishing. It lists every Search Console property your account can read and the
  sites that use each one, with **Create site** beside the rest. Old links still work. See decision 0095.

### Building a brief

- **Set a brief up while it builds.** Write the instructions, pick the folder and set the target score on the screen that
  shows the progress, which now names the page being read. See decision 0100.
- **Search for related keywords while you choose the pages.** **Choose pages** offers the searches Google relates to
  yours. Pick some and their results join the list, with your selections kept. Each one costs one more search. See decision 0101.
- **Add your own pages.** Type addresses under **Choose pages**, or under **Pages** in a brief already built, to count them
  with the ranking pages. With **Choose pages** on, a search that finds too few now asks for some of yours instead of
  failing. See decision 0104.
- **The API and AI agents can do the same.** Cover related searches and add your own pages through the API or the MCP
  server, and set your own targets through the API.
- **Every website has its icon beside it.** See decision 0098.

### The brief panel

- **See every term in one table.** The table button beside **Terms** opens them all, with weights, ranges and
  your count. Search it, sort it by any column and copy it to a spreadsheet.
- **See the words a brief left out, and why.** The table's **Left out** tab lists them with the pages using each. Select any to
  add them in one rebuild, with no new search. See decision 0102.
- **Compare the draft with the ranking pages.** **Compare** shows words, headings, paragraphs, images and reading grade
  beside the usual range and beside every page read.
- **Set your own targets.** From **Compare**, set a word goal and ranges for headings, paragraphs and images. Your
  ranges count in the score at once, are marked "Set by you" and survive a rebuild. See decision 0097.
- **See where each AI fact came from.** A fact opens to the answers that said it and the pages they cited. **How these
  facts were found** gives the question and how many answers came back. **Pages** shows which AI products cite each
  ranking page.
- **Send questions and headings to the instructions.** Each line in **Outline** has a button that adds it for the writer.
  See decision 0099.
- **Copy or download the brief as Markdown**, from the ⋯ menu. The instructions are included. See decision 0103.

### The editor

- **Bringing in a live page brings its SEO title, meta description and slug**, unless you have filled them in.
- **The side panel switches between Brief and Publishing.** Publishing was Properties. Its search preview now follows
  Google's layout, with the site's icon and name, and cuts a title or description that is too long with "...". The day a
  brief was built moved to the ⋯ menu. See decision 0119.
- **Pressing an image no longer moves the page**, and the terms list has one tidy header.
- **Easier on a phone, and fewer words.** Tapping a field on an iPhone no longer zooms the page. People and All sites fit
  a phone screen. Explanations across the app are shorter. The guide has the detail. Checkboxes and menus
  follow the dark theme, and every sort menu says it is one.

### Search Console

- **Import every split Search Console gives**: a page's searches by country and device together,
  search appearance by country, device and search, branded searches where Google tells them apart,
  and figures by hour. Google keeps hours for about 10 days, so they build up from now on. After
  upgrading, the automatic import fills in the rest for the days you have. That can take many hours,
  and a busy site needs nearly twice the room. See decision 0093.
- **Ask an AI agent about your Search Console figures.** The MCP server has five new tools: list your sites,
  see what is stored, query it by any mix of page, search, country, device, search appearance, brand, day or
  hour with filters and a period to compare with, and find pages losing clicks and searches close to
  the top. The same is in the API. It reads what is stored, so it costs nothing and can go back further
  than Google does, and each answer says what it leaves out. Only an owner's or admin's token can. See
  decision 0094.
- **Search Console answers say more plainly what they lack.** A period with days that were never imported is
  marked partial, and so is its total, instead of looking like a time with no traffic. Asking for a split Google
  refuses, such as generative AI by query, says so instead of giving 0. A misspelled field in a Search
  Console query, through the API or an AI agent, is refused by name instead of ignored. See decision 0117.
- **Search Console imports ask Google for much less.** Days Google says had no clicks and no impressions are
  no longer asked for split by split. What is stored is the same.

## 1.7.0

**Before you upgrade:** take a database backup, as always. If you have imported Search Console,
the first run after upgrading fetches much more and can take hours in the background.

**Existing briefs keep their terms and content scores until you rebuild them.** Choose **Rebuild
brief** in a brief's **More** menu to get the new term weights, AI facts and reading grades. A
rebuild can move a draft's content score. Builder 0.20.0, scorer 0.10.0.

### AI search score

- **AI search score.** A second score out of 100 beside the content score in the brief panel:
  70 for how much of what AI answers say is in the draft, 20 for answering up front and 10 for
  being clear and quotable. Press **Check the draft** to have a small language model mark the facts;
  fixed rules turn the marks into the number, and you can change any mark. The first check on a brief
  costs about 4 US cents and later ones about 1. **Lines of the draft go to Google's Gemini through your
  DataForSEO account, only when someone presses the button.** Owners and admins can change the split in
  **Settings → Scoring**. It replaces the AI search advice and the facts checklist; marks already made are
  kept. It can also be read through the API and by AI agents. See decisions 0074, 0077 and 0084.
- **Facts about different products are separate points** in the AI search score (builder 0.19.0, scorer
  0.9.0). Covering one camera's night vision no longer covers another's. Rebuild a brief to get this.
  A keyword that asks for no amount now needs one fact that many answers give to get a score, not two. See decision 0091.
- **Skip an AI fact that is not for the draft.** It moves to a **Skipped** list at the bottom of the AI
  search score and can be brought back. The score does not change: it still counts as not covered. The API
  gives each fact's `ignored`. See decision 0090.
- **Facts name the product they are about** (builder 0.18.0). "Excellent for driveways and backyards"
  under a camera's name now reads "Acme Two: excellent for driveways and backyards", and one that no
  heading names is left out. The same remark on two products is two facts, so a "best ..." keyword
  can get more facts than before. How-to keywords hardly change. Rebuild a brief to get them. A mark on
  a fact whose wording changes is dropped. See decision 0089.
- **Facts leave out offers to the reader** (builder 0.16.0). A line such as "If you tell me about
  the house, I can give a closer estimate" is no longer kept as a fact from AI answers. Rebuild a
  brief to drop them. See decision 0077.
- Scorer 0.7.0 adds the AI search score. Content scores do not change.

### Terms and Google's language data

- **Words Google recognizes can become terms** (builder 0.17.0). Add a Google key and English
  briefs also use the words Google's Natural Language service finds on at least three ranking
  pages. They get an amount and a weight and count in the score. Only the ranking pages' text is
  sent to that service, never your draft. Adding a key can change a draft's score once its brief is rebuilt: on
  62 saved ranking pages the move was 1.5 points typically and 6 at most. Without a key nothing
  changes. See decision 0078.
- **Terms are weighed by TF-IDF** (builder 0.15.0). A term's weight now comes from how often
  the ranking pages use it, against how rare it is in everyday English, instead of a mix of
  four signals. **Why this term** shows both figures. Existing briefs keep their weights until
  you rebuild them. On 62 saved ranking pages a rebuild moved the score by 1 point
  typically and 6 at most, and some terms changed group. See decision 0075.

### The brief panel

- **A new layout for the brief panel.** Target keywords are always listed, above the terms.
  With Google's language data the terms have **All**, **NLP** and **Other** tabs, and **To do
  only** is its own switch. A term's view shows Google's salience and type beside the counts
  from each ranking page, and **View all entities** lists every word Google recognized with
  the reason any was left out. The content score and the AI search score sit side by side at
  the top, and each shows its parts as points out of their share, such as "14 of 70". Outline,
  Pages and Readability are small buttons under them. Neither score's number changes. See
  decisions 0079 and 0080.
- **The writer's brief is now called Instructions, and is a view in the brief panel.** It opens by itself the first time a
  browser shows the panel, then waits behind an **Instructions** button under the scores. A dot
  on the button says it has changed since they read it. See decision 0087.
- **Every check reads as a goal, with a dot that says whether it is met.** This covers the AI search score's
  checks, its tips and Readability. See decision 0092.
- **Readability has a reading grade** (builder 0.20.0, scorer 0.10.0): Flesch-Kincaid, beside the ranking
  pages' own. It never changes a score. Rebuild a brief to get the pages' grades.
- **Rebuild a brief from the same pages.** **Rebuild brief** is now in the brief's **More** menu, and works in
  **Pages** without changing a selection. Use it after an upgrade to get the current terms and AI facts in an
  older brief. **Pages** says when an older version built the brief. A rebuild uses the saved search,
  pages and AI answers, and keeps the draft.

### Importing a page

- **An imported page keeps its title.** Many sites put the H1 in a banner above the article, and the import
  left it out. A tip now says when a draft has no H1.

### Google Search Console

- **Import everything else Search Console has**: devices, the property's own daily
  totals, search appearance, image, video, news, Discover and Google News, and
  Google's generative AI figures. Nothing shows them yet, but Google deletes each day
  after 16 months, so they are kept now. The totals you see stay web search only. If
  you have already imported, they are filled in for the days you have; press **Import**
  with 16 months to go further back. It can take many hours and several gigabytes on a
  big site. See decision 0081.
- **New days of Search Console come in by themselves**, looked for about every six hours once
  a first import has been started. It can be turned off for each property. Settings, Sites warns when Google is
  disconnected, access is lost or nothing has finished for three days. Upgrading turns it
  on for properties already imported, and the first run can take hours in the background.
  See decision 0082.
- **Search Console's newest days are fetched before they are final**, and kept apart. The window
  says which dates are provisional and can still change. Nothing counts them yet. See decision
  0085.
- **Search Console history is only deleted on purpose.** Taking a property off its last site, or
  deleting that site, used to delete its figures. Now they are kept unless you ask, and listed
  in Settings, Sites for any site to use again. Deleting them names what is lost and needs the
  property's name typed. Reconnecting with another Google account continues with the same
  history. See decision 0086.

## 1.6.0

**Upgrade before 14 January 2027** to keep ChatGPT in new briefs. OpenAI shuts down the
model that ChatGPT's answers came from on that day.

**Before you upgrade:** take a database backup, as always. Existing briefs and scores do not
change until you rebuild a brief. `OPENOPTIMIZE_AI_WEB_SEARCH` no longer does anything, so
remove it if you set it.

### Publishing to WordPress

- **Send a draft to WordPress** from the editor, as a post or a page. Connect
  a site under **Settings → Publishing** with an application password; no
  plugin is needed. The text goes across as ordinary blocks, with the title,
  slug, excerpt, categories and tags, and uploaded images go into the site's
  media library. See "Publish to WordPress" in the guide and decision 0068.
- The SEO title and meta description go to Yoast SEO, All in One SEO, SEOPress
  or Rank Math. For other sites there are buttons to copy them.
- **Sending again updates the same post.** If someone has changed it in
  WordPress since, nothing is written until you choose to overwrite it or send
  a new draft. Nothing is ever deleted from WordPress.
- **Publish, schedule or publish privately**, after a dialog that names the
  site, the address and the time. Members can unless the site is limited to
  owners and admins. Guests, viewers and shared links can't send.
- **From the API and AI agents:** list the connected sites, choose how a brief
  is filed, send it and read how it went, with two new webhooks,
  `publication.sent` and `publication.failed`. A token can only send drafts
  and posts for review unless the site allows it to publish live.
- `OPENOPTIMIZE_PUBLISH_ALLOW_PRIVATE=1` allows a WordPress inside your own
  network. It is off by default.

### Google Search Console

- **Connect Google Search Console** in Settings, Sites, for the whole
  organization or for one workspace. OpenOptimize asks for read-only access and
  nothing else. It needs Google keys of your own, which the new guide page
  explains.
- **Import Search Console figures for a site.** Choose its properties and how far
  back to go. The import runs in the background, keeps to Google's limits, and
  can be stopped and continued. A whole-domain property is cut down to what the
  site covers, and a page in two properties is counted once. Figures are added up
  page by page, so impressions can be a little higher than the total Google shows.
- **See what Search Console says about a site**: its last 28 days, and every
  address Google shows that matches none of its pages, with why. A page that gets
  clicks but is missing from the sitemap joins the site's pages. Page profiles gain
  their searches as anchor phrases, and their clicks and impressions, ready for
  internal link suggestions. Content scores don't change.

### What AI answers say

Rebuild a brief to get these. The builder goes from 0.9.0 to 0.14.0.

- **AI answers are collected as people see them.** ChatGPT and Gemini are now asked on
  their own websites, through DataForSEO, instead of through their models' APIs. Each is
  asked the main keyword 6 times. Claude and Perplexity are no longer asked, as they can
  only be reached through an API. DataForSEO does not say which kind of account or exactly
  which model answers. A brief's AI answers cost about US$0.05 instead of about US$0.22,
  and ten test keywords gave about 27 facts each. Existing briefs still show Claude and
  Perplexity until you rebuild them. See decision 0043.
- **Cleaner facts.** A fact now says what it is about: "Oil-Based Paints, touch dry: 6-8
  hours" instead of "Touch Dry: 6-8 hours". Page titles, bare list entries and sentences
  that only make sense after another are left out, and no two facts contradict each other.
  A place a website guessed its reader is in does not become a fact. A mark on a fact whose
  wording changes is dropped. See decision 0067.
- **More prices and times.** Answers that give nearly the same amount ("$300 to $900" and
  "$350 to $900") now back each other, and amounts in tables and headings are read. See
  decision 0073.
- **An engine that gave no usable answer is named**, in the brief and in the API and MCP.

### Fixes

- An image that can't load keeps its place, so its label no longer covers the text.
- The score panel keeps keyboard focus when you move between its views.
- A brief or shared link that no longer exists is not asked for again every 2 seconds.
- Saving a budget no longer puts another month's figures under the month showing.

The scorer version is the same as in 1.5.1.

## 1.5.1

**A security update.** Upgrade soon if anyone you don't fully trust can edit
a draft, including through a share link. There is nothing to change in your
settings or drafts.

- **Reading a draft no longer slows the whole app down.** Someone who could
  edit a draft could save text that took the server so long to read that the
  app stopped answering for everyone. The time now grows in step with a
  draft's length, for drafts already saved too. Versions 1.0.0 to 1.5.0 are
  affected. See
  [GHSA-xff3-vpqx-7w33](https://github.com/OpenOptimize/openoptimize/security/advisories/GHSA-xff3-vpqx-7w33).
- **More ways of writing an uploaded image's address are recognized,** so a
  private image key pasted into a draft is removed more reliably.

The builder and scorer versions are the same as in 1.5.0.

## 1.5.0

**Before you upgrade:** take a database backup. This release adds database
checks that a brief's draft, uploads, share links, tags and guest assignments
sit in the brief's own workspace. If an existing install has rows that break
that rule, the upgrade stops, changes nothing and lists them; decision 0060
says how to fix them. Restoring a backup taken before this release now uses
the new steps in "Back up and restore": a plain `pg_restore --clean` fails
over the new schema.

### Writing

- **Focus mode** gives the writing page the whole window at every width. The
  app bar, menu and brief panel step back; the toolbar, save state and score
  stay, and the score opens the brief as a drawer. Turn it on with the expand
  button beside Export or ⌘⇧\ (Ctrl+Shift+\), and leave with Leave focus,
  the shortcut or Esc. This browser remembers it. Shared links have it too.

- A **Slug** field under the SEO title and meta description, shown as
  `/best-gutter-guards`. **Use the keyword** fills it in. It is tidied into a
  slug when you leave the field and on save, never while you type; text with
  no letter or number is named under the field and the last saved slug stays.
- A **Brief | Properties** switch in the sidebar, remembered per browser. The
  Properties pane shows a search-result preview from the SEO title,
  description and slug, a **featured image** (the draft's first image, none,
  or one you choose or upload) with its alt text, and an **excerpt**. They
  save with the draft. Viewers and view-only links can read them. See
  decision 0061.
- **A refused slug no longer stops the draft saving.** The rest of the save
  stands, the draft keeps its last slug, and the slug field and the folded SEO
  line say why. On the API and share-link routes a bad slug now gives a 200
  with a `slug_note` instead of a 400, so a caller that relied on the 400
  should read `slug_note`. Autosave no longer resends a save the server
  refused as invalid; it shows "Not saved" with the reason and sends again on
  your next change. See decision 0065.
- **Exports carry the page properties.** Markdown front matter gains `slug`,
  `excerpt`, `image` and `image_alt`; the HTML download gains Open Graph tags
  and `openoptimize:slug` and `openoptimize:excerpt`; Word gets them as
  custom document properties. Empty fields are left out, nothing goes into
  the text, and Copy is unchanged. The "Paste and export" guide has a table of
  what each format carries.

- **Phone widths.** Every screen and dialog was checked at 390 px in both
  themes. Choose pages now wraps long titles and notes instead of cutting
  them, the Pages panel's Rebuild bar sits on the panel's edge, and the search
  hint ends with an ellipsis instead of being cut mid-word.

### Settings and scoring

- One **Settings** screen with sections, each at its own address: Workspace,
  Scoring, Sites, People, API and webhooks, and Usage and budget. On a phone
  Settings is a list that opens each section. People, API and webhooks, and
  Usage leave the main menu; their old addresses lead to their sections.
  Settings shows only the sections a role can change, so it is for owners and
  admins.
- The **Scoring** screen is now **How scores work**, for reading only: the
  recipe, the workspace's split with a **Change** link for those who can, a
  worked example and the AI search advice. Its +/- steppers, which changed
  only the example, are gone; the split is changed in **Settings → Scoring**.
  The score's **Explain** panel links to it.
- The **Custom weights** label is gone from the Explain panel, the Pages
  panel, the shared writer view, the Google Docs sidebar and the MCP text. A
  split other than 65 / 10 / 25 is given as one plain line in the Explain
  panel, such as "This brief weights coverage 70, usage 10, structure 20."
  The API and MCP still return `weights`. See decision 0038, amended.

### Running it

- The database itself now refuses a brief's draft, upload, share link, tag
  or guest assignment filed under another workspace, whatever writes it. See
  "Before you upgrade" above and decision 0060.
- `manage.py create_owner --email <email>` creates the first owner from the
  server, asking for the password twice or reading `--password-file`; it
  never takes the password as an argument or prints it.
  `OPENOPTIMIZE_SETUP_IN_BROWSER=false` turns the browser setup page off. See
  decision 0058.
- `manage.py sample --workspace <id or name>` adds the sample brief to a
  published install's workspace for demos and trials, without making an
  account or spending anything. `--replace` refreshes it.
- The tunnel's `cloudflared` image is pinned to 2026.12.2;
  `CLOUDFLARED_VERSION` moves it to a newer release.
- The install guide covers restoring a `pg_dumpall` backup and gives a
  nightly backup example that keeps the last seven.
- `web` and `worker` say at start-up which image they are running. A local
  build that isn't tagged `dev` warns, with how to get the published image, so
  a build from source never runs as a release without saying so.
- The docs now pull with `docker compose pull --policy always`. A plain
  `docker compose pull` skips a version tag already on the machine, so a local
  build under a release's tag was never replaced.

### Sites

- Read pages. Owners and admins read a site's pages: each page's title,
  headings, text and links, and a profile of the phrases that name it and the
  terms that set it apart from the site's other pages. Reading again only
  fetches pages that changed. A redirect or canonical to another page of the
  site makes the old address an alias, never a second page; pages that ask not
  to be indexed, are kept out by `robots.txt` or don't answer are marked and
  left out. Plain reads cost nothing; a page the site turns away is paid for,
  and the budget is asked first. Page links are exported as `page-links.json`.
  The worker reads sites on a thread of its own (`WORKER_SITE_THREADS`,
  default 1). See decision 0059 and the new guide page "Let OpenOptimize read
  your site".
- Every page read now names itself `OpenOptimizeBot/<version>`, so a
  `robots.txt` group for `OpenOptimizeBot` applies. A self-hosted install can
  add its name with `OPENOPTIMIZE_INSTALL_NAME`.
- A site is read no faster than its rate however many site threads or workers
  read it: they take turns in the database. See decision 0063.

## 1.4.0

Builder 0.9.0, scorer 0.6.0. Every draft gets the same content score as
under 0.4.0.

**Before you upgrade:** take a database backup. The update adds its tables by
itself; there is nothing else to do.

### Writing

- The brief panel's switch reads **Keywords · Terms · To do**. **Keywords**
  lists the main keyword and each "also cover" keyword, each with its uses
  against its range and its checks, apart from the terms picked from the
  ranking pages. **Terms** (was "All terms") and **To do** list those terms
  only. The score is unchanged. See decision 0057.
- On a phone or tablet, a score chip in the editor bar shows the live score
  and opens the brief.

### Screens

- On a phone, the menu opens as a drawer from a **Menu** button instead of
  sitting as an icon rail, so the page gets the full width.
- On a wide screen, the full menu can be folded to icons with **Collapse
  menu**, or ⌘ \ on a Mac and Ctrl \ elsewhere. Your browser remembers it.
- The theme has a third choice, **System**, which follows your device's light
  or dark setting and switches with it. New browsers start on System; a
  choice already made is kept. The writing page's own light or dark is
  separate, as before.

### Page properties

- A draft can hold its URL slug, a featured image with alt text, and an
  excerpt, saved with the draft like the SEO title and description. These are
  set through the API and MCP for now; the screens for them come in the next
  release. They never change the score. See decision 0054.

### API and agents

- `GET` and `PUT /api/v1/briefs/{id}/draft` read and save a draft, including
  its page properties. Saving needs a token that can write.
- `GET /api/v1/uploads/{id}` returns an image uploaded to a brief.
- The MCP server has `get_draft` and `save_draft`.

### Running it

- `manage.py load_seed <file> --workspace <id|default>` loads saved example
  briefs and drafts without building them again, so a demo or trial can be
  filled or reset at no search cost. `--clear` removes the workspace's briefs
  first. See decision 0056 and **Load example briefs** in the install guide.

### Sites

- Sites. Owners and admins tell OpenOptimize which websites a workspace writes
  for, under **Settings**: the parts of the web each covers (a host and path,
  such as `example.com/au/`, with parts left out), the countries it is written
  for, and its sitemaps and pasted page addresses. Members and viewers see them
  read-only. A site never limits who sees which brief. One site is the default,
  and new briefs are written for it.
  A brief can be given a site through the app's API; deleting a site keeps its
  briefs. Exports include `sites.json` and its scopes, markets and sources. Find pages reads a site's sitemaps, for free, and shows how many pages it has and the most reading them all could cost; pages are exported too. See
  decision 0053.
## 1.3.0

Builder 0.9.0, scorer 0.6.0. Every draft gets the same content score as
under 0.4.0.

**Before you upgrade:** take a database backup. Access moves from the
organization to each workspace; everyone keeps the access they had, and
owners stay owners.

### Briefs

- Folders and tags. A brief sits in at most one folder and can carry several
  tags, to group briefs by client, site or campaign. The briefs list filters
  by folder and tag, and each row shows its folder and tags. Deleting a folder
  or tag never deletes a brief, and a duplicate keeps both. The API lists and
  filters by them, and a workspace export includes them. See decision 0046.

### Cost and budget

- Every paid search, AI answer and page fetch is recorded against its brief
  and the person or API token that started it. Saved results are recorded at
  no cost. A brief's cost shows in its **More** menu, and the API returns it.
- A **Usage** screen for owners and admins: this month so far by brief and by person,
  and earlier months.
- An optional monthly budget in US dollars, off by default. Before a build or
  import that could take the month over it, people see the estimate and the
  budget left, and only an owner or admin can go ahead. Nothing is stopped part way.
  The workspace export includes `usage.json` and `budget.json`. See decision
  0050.

### People

- Access is set per workspace, with five roles: owner, admin, member, viewer
  and guest. A viewer reads every brief and changes nothing. A guest reads and
  writes only the briefs given to them, and finds them under **My briefs**.
  Everyone keeps the access they had: owners stay owners and members become
  members of their workspace.
- Removing someone, or leaving, can be undone for 90 days. Invites can go to an
  email that already has a login: the person signs in, then accepts.
- Reset links work only for a login that is in no other organization.
- Access tokens, webhooks and invites act with what their maker can do now.
- A tab left on one workspace while another tab switches stops saving and
  asks you to reload. What you had not saved is kept in the browser and
  offered back after the reload.
- Deleting a workspace signs out only people with no other workspace left.

### Writing

- A readability guide beside the score: your draft's average sentence length
  and share of long sentences (over 25 words), against the range on the
  ranking pages. A guide only; it never changes the score. Briefs built
  before builder 0.9.0 show your figures with no range until they are rebuilt
  from Pages. See decision 0048.
- The SEO title and meta description fold away to one line that still shows
  each length. Your browser remembers the choice.
- **What AI answers say**: the facts AI answers repeat for the keyword, as a
  checklist in the brief panel. Each shows the engines that said it and how
  many answers. Mark a fact once your draft covers it; the panel counts the
  marks ("4 of 6 marked"). It is your own checklist: nothing is matched
  automatically, and it never changes the score. Marks are saved with the
  draft, copied when a brief is duplicated, included in a workspace export,
  and can be changed through a share link that can edit the draft. Briefs
  built before builder 0.8.0 have no facts until they are rebuilt. See
  decision 0049.
- **Mark as done.** A button in the editor header marks a draft done when the
  writing is finished. The header then shows who marked it and when, and
  pressing the button again undoes it. Editing a done draft keeps it done and
  shows "Edited since done". The briefs list has a **Done** pill and a **Done**
  tab. Anyone who can edit the draft can do this, including through a share
  link that can edit; a view-only link sees the status. It never changes the
  score. See decision 0052.

### API and webhooks

- A delivery attempt cut off by a crash or restart now shows in the delivery's
  attempt history as interrupted, instead of disappearing once a later attempt
  succeeds.
- A brief's draft can be marked done and undone with
  `PUT /api/v1/briefs/{id}/done`. Briefs carry `done`, and `state=done` lists
  them. A `draft.done` webhook event is sent when one is marked done. The MCP
  server has a `set_done` tool and shows `done` in `get_brief` and
  `list_briefs`. A workspace export includes the state.
- Reading a brief (`GET /api/v1/briefs/{id}`) returns `facts`, each with its
  engines, how many answers said it, and whether the writer marked it. The
  MCP server's `get_brief` lists them too.

### Running it

- The cache that keeps searches, AI answers and pages from being paid for
  twice can now live in S3-compatible storage (AWS S3, Cloudflare R2, MinIO
  and others), so several servers can share one. Set
  `OPENOPTIMIZE_CACHE_BACKEND=s3` and the bucket. Nothing changes when it is
  not set. Each outside service also sits behind one switch, ready for others
  later. See decision 0047.

### Security

- A workspace export now also takes the mail password, the database
  password, the Cloudflare Tunnel token and the shared cache's keys out of
  text people pasted into a draft or note, as it does the install's other
  keys. See decision 0040.

### Look

- The briefs list's headings line up with their values, and the folder, tag
  and sort menus keep their arrow inside the padding.
- The search box shows one focus ring, not two.
- Selected text reads clearly in every panel and drawer, not only the draft.
- The **Custom weights** label is gone from the briefs list and the score
  panel beside the draft. The score's **Explain** panel and the **Scoring**
  screen still show the split.
- The menu shows the app's version, not the brief builder's.
- On desktop the whole brief panel scrolls as one, so a long writer's brief
  no longer hides the terms. Only the panel's header stays put.

## 1.2.0

Builder 0.8.0, scorer 0.5.0. Every draft gets the same content score as
under 0.4.0.

**Before you upgrade:** take a database backup first and keep it safe: it is
the only way back to 1.1.0, and it still holds webhook secrets readable. Image
addresses copied out of 1.1.0 stop working wherever they were pasted, such as
a CMS, an email or a Google Doc, unless the reader is signed in. Copy or export
the draft again after upgrading, and purge any proxy or CDN cache in front of
your install. Strictly this would be 2.0.0 under
the rule above; it stays 1.2.0 because 1.1.0 had been out for two days. See
**Upgrading** under **Security**.

### Security

- Shared brief replies now tell browsers and proxies not to store them
  (`Cache-Control: private, no-store`), and the shared brief and draft
  replies vary on `Origin`, so an ended link's brief can't be served from a cache.
- API tokens and webhooks check that the person who made them still has
  access every time they are used, not only when the person is removed. A
  deactivated person's tokens and webhooks stop at once, and work again if
  their access comes back. Deliveries due while their access was gone fail
  and are not sent again.
- A brief build or page search started through the API or in the app
  checks, before it spends anything, that the person who started it still
  has access. If not, it fails with "The person who started this build no
  longer has access. Try again." Jobs queued before the upgrade run as
  before.
- A workspace export now takes the link key out of text people pasted into a
  draft or note, as it does the install's other keys.
- An uploaded image no longer loads for anyone, forever, from its address. In
  the app it needs a sign-in to its workspace. Through a share link it loads
  only while that link is active. Copies and exports carry a long address
  that works without signing in until the brief is deleted, so pasting into a
  publishing tool still works. A writer's copies carry an address made for
  their link, which stops when the link is ended and never contains the link
  itself. Copying with the keyboard now does the same as **Copy draft**. A
  draft never keeps an image key or a link, however the image was added or
  its address was written, nor in a link or written text. A duplicated
  brief gets its own copy of each image in its writer's brief. A share link
  lists only the images the draft and writer's brief show. Image keys are
  kept out of the logs, including the development server's, and database
  queries are never logged. Images are no longer kept by shared caches:
  they're sent as `private, max-age=300`. Deleting a brief now warns that
  published pages still linking to its images will break. See decision 0041.
- Images loaded through a share link have their own request budget,
  `OPENOPTIMIZE_SHARED_IMAGES_PER_LINK` (600 a minute by default).

**Upgrading:** image addresses copied out of 1.1.0 stop working wherever they
were pasted, unless the reader is signed in. Copy or export the draft again to
get addresses that work, or let your publishing tool copy the images in. If a
proxy or CDN sits in front of your install, purge its cache: it may still hold
images under 1.1.0's year-long cache header. Browsers that already hold an image
can keep showing it from their own cache.

### Briefs

- A brief now keeps the facts AI engines give for its keyword. ChatGPT,
  Perplexity, Gemini and Claude are each asked 3 times through DataForSEO,
  and Google's AI Overview and AI Mode answers are added. A fact is kept when
  at least two answers say it, with the answers that did. The brief records
  what the answers cost. A rebuild with the same settings pays nothing more
  for answers already saved.
  Nothing is scored against the facts yet. Builder 0.8.0. See decision 0043.
- The engines are asked to search the web for their answers where they can,
  which costs more per brief. Set `OPENOPTIMIZE_AI_WEB_SEARCH=false` to turn
  that off; Perplexity's Sonar searches by default either way.

### Workspaces

- Owners can export everything in a workspace as one zip file from
  **Settings**: briefs, drafts as JSON and Markdown, writer's briefs, uploaded
  images, share links, people and settings. Passwords, tokens and secrets are
  never included, and links or keys pasted into drafts are replaced with
  `redacted`. The download is for the owner who asked and works for 24
  hours. See decision 0040.
- Owners can delete a workspace for good by typing its name. Everything in it
  goes, everyone in it is signed out, and people in no other workspace lose
  their account. Shared cache files stay. A delete that would touch another
  workspace's data is refused and deletes nothing, in either direction.
  Brief builds and page imports in that workspace stop before paying for
  anything more.
- The web server now runs threaded workers (four threads each), so a long
  download is not cut off by the request timeout.

### Writing

- Owners can change how a workspace's 100 points are split in **Settings**:
  pick Default (65/10/25), No structure, Coverage only or No usage penalty,
  or enter three whole numbers that add up to 100. Members can see the
  split. New and rebuilt briefs keep the split they were built with;
  existing briefs don't change. A score made with any other split is marked
  **Custom weights** in the app, the shared view, the Google Docs sidebar and
  the MCP server, and the API returns each brief's `weights`. See decision
  0038.
- A rebuild now rescores its draft in the same step, so a draft never shows
  a score from the old split or terms. If scoring fails, the score is cleared
  and the briefs list says **Score unavailable** until the next save.
- **AI search advice** sits under the score. Five plain checks: a short
  answer first, at least two sections with text, some question headings, a
  list or table, and an SEO title and description of the right length. It is
  advice only, with no number. Click it to see what each check found and how
  to fix it. It never changes the score or the workspace's split. The
  **Scoring** screen lists the checks and shows them for its worked example.
  See decision 0039.
- Importing a page the brief builder already paid the page-fetch service for
  no longer pays for it again. Every payment is kept as its own record,
  so no reply, retry or race leads to paying twice for a page within a day. A reply
  from the service that can't be read is now counted in the spend tally, and
  temporary files a crash leaves in the cache are cleared after a day.
- Importing a page runs in the background, so a slow page no longer ties up
  the app for everyone else. The dialog shows how it is going, and a page
  that can't be read says so and can be tried again. The dialog can be
  closed while an import runs, and anything you type meanwhile is kept.
  See decision 0037.
- A draft nobody has written in no longer keeps a score of 0 from an earlier
  rebuild or term change. It says **Not started** and stays out of the
  workspace's average score.
- Small fixes at phone widths, and the Outline's row counts read correctly in
  the singular.

### Running it

- `docker compose` no longer warns that `OPENOPTIMIZE_BIND` is not set when your
  `.env` has no such line. The port still listens on all addresses, as before.
- Share link tokens are no longer stored readable. The database keeps a hash
  to find each link and a copy encrypted with the link key, so the links in a
  leaked database or backup can't be opened without the key. Links made before the upgrade are
  converted when you update and keep working, and the Links screen still
  copies them. The key is the new optional `OPENOPTIMIZE_LINK_KEY`, or
  `DJANGO_SECRET_KEY` when it is not set. If the key changes, links still
  open but show **Can't copy**. Ended links no longer send their token to
  the Links screen. See decision 0042.
- New `manage.py end_sessions` signs everyone out and ends every unused
  password reset link, for when a database backup may have leaked: a backup
  holds the sessions of everyone signed in. See
  "If a backup gets out" in the install guide.
- New `manage.py end_links` ends every share link, for when an older backup
  (which holds links readable), a backup together with its link key, or a
  session from any backup may have leaked. The install guide also lists the
  access tokens, invites and people to check if an owner's session was used.
- Django's query log stays off at every log level, so session keys and link
  tokens never reach the logs.
- The Links screen no longer shows a brief from another workspace, and a
  brief no longer shows another workspace's link label, if a link row ever
  disagrees with its brief. A link whose sealed copy is not its own is never
  sent.
- The worker now imports pages as well as building briefs, so imports need
  it running. It keeps two threads for imports alone; set
  `WORKER_IMPORT_THREADS` to change that.
- Page cache entries are moved to one spelling of each address the first
  time the web container or the worker starts (`manage.py
  normalise_page_cache`). It runs once.

### Scorer package

- `@openoptimize/scorer` can now be installed from npm. Each release is
  staged by the release workflow and approved by a maintainer before it goes
  live.
- `readiness()`, `readinessFromDoc()`, `tablesInDoc()`, `listsInDoc()` and
  `isQuestion()`, with the thresholds, are new exports, and the command line
  has a `readiness` operation. Nothing existing changed.

### API and webhooks

- Webhook signing secrets are no longer stored readable. They are encrypted
  with the link key, so whoever holds a database dump made after this update,
  without the link key, can't sign deliveries. Existing webhooks are converted
  when you update and keep signing as before. Secrets are still shown once,
  when the webhook is made. If the link key is lost or changed, webhooks
  sealed with the old key can't send: their deliveries fail, and the webhooks
  have to be made again, or the old key set back. The backup you take just
  before updating still holds the secrets readable: keep it safe, and delete
  it once you no longer need to go back. To go back to an older release,
  restore that backup. See decision 0044.
- A brief's webhook delivery is no longer lost if it can't be queued when the
  build finishes. A build's result is only kept together with its delivery;
  otherwise the build fails with a delivery of its own, or is tried again. If
  even that can't be queued for a day, the build is failed without its
  delivery and the error is logged, so the brief doesn't stay building.
- Only one attempt of a delivery is sent at a time, even when a worker is slow.
  A delivery can still arrive twice after a restart, so deduplicate on its ID.
- Turning off a webhook, or removing the person who added it, no longer waits
  for a delivery being sent, and a delivery checks the webhook is still on
  just before it sends. The address lookup now counts toward the 10-second
  deadline.
- A webhook host that does not exist yet, for example while DNS changes
  spread, is retried for the first four tries before the delivery fails.
- Webhooks never use a proxy. The API guide and decision 0033 now say so.

## 1.1.0

Builder 0.7.1, scorer 0.4.0. This release fixes security advisory
GHSA-7vwr-m6qx-vmwh: upgrade if you share links. See **Security** below.

### Writing

- Write the SEO title and meta description above the draft, with the length
  to aim for beside each. Downloads carry them: front matter in Markdown, the
  title and description tags in HTML, and the file's properties in Word.
- New briefs score them: the keyword in each and the length of each, worth 15
  points of 100. Structure is now a quarter of the score (65/10/25). Briefs
  built earlier keep their split and checks and score as they did. See
  decision 0029.
- Score a page that's already live: on a blank draft, import it from its URL
  and its headings, text, links and images come into the editor. If the page
  can't be read directly, the configured page-fetch service is used, and the
  result is kept for 24 hours so a retry doesn't pay twice. See decision 0034.
- Keep instructions for the writer in a writer's brief beside the draft. It
  is never scored and never exported. A share link can let the writer change
  it. Pasting a table headed "Brief" offers to move it there. See decision
  0030.

### People

- Email an invite or a password reset link, as well as copying it, when the
  install has mail settings in `.env`. Without them nothing changes. See
  decision 0020 and the People guide.

### Google Docs

- New: a Google Docs add-on (`packages/google-docs`) scores the open Google
  Doc against a brief, using a share link, and syncs the draft back to
  OpenOptimize. There is a page for it in the user guide.
- Sync and Overwrite read the Google Doc at the moment you press them, so
  text you just deleted is never sent. If the Doc can't be read, nothing is
  saved. After a conflict, Reload brief keeps Sync off until you choose
  Overwrite, so a newer draft in OpenOptimize is never replaced without your
  say.
- The first Sync from a Doc that has never synced with a brief no longer
  replaces a draft written in OpenOptimize. The sidebar shows the draft and
  asks before overwriting it.
- A sync that finishes after you disconnect or change the link is still
  remembered, so it is no longer reported later as someone else's save.
- Write the SEO title and meta description in the sidebar. They score as in
  the web editor and are saved with the draft when you sync.
- The sidebar scores and syncs the article tab, whichever tab is open. A tab
  named "Brief" is never scored or synced. The writer's brief from
  OpenOptimize shows at the top of the sidebar.

**Upgrading:** replace `Code.gs`, `appsscript.json` and `sidebar.html` in the
Apps Script project together. The sidebar checks that `Code.gs` comes from
the same release and shows an error if not. After upgrading, each Doc asks
once before its first Sync replaces a draft that has content.

### Public API, webhooks and agents

- New: a versioned API at `/api/v1` for scripts and other tools. An owner
  makes access tokens on the **API and webhooks** page; a token works in its
  own workspace only, with a member's reach. It can create and read briefs
  and score a draft without saving it. The OpenAPI description is at
  `/api/v1/openapi.json`. See decision 0033 and the API guide.
- New: webhooks tell another system when a brief is ready, has failed or is
  waiting for pages to be chosen. Each delivery is signed and retried.
- New: an MCP server (`packages/mcp`) lets AI agents create briefs and score
  drafts through the same API.
- Removing someone from the workspace revokes the tokens they made.

### Screens

- Every screen and dialog works at phone widths (360 px and up): headers wrap,
  dialogs scroll, and image controls are big enough to tap.

### Briefs

- The keyword is always an essential term, from once upward, even when few
  pages use it word for word. A keyword over four words also keeps its
  longest part that three or more pages use across equivalent spellings.
- Equivalent terms earn credit once per use, including terms that were added
  by hand. The combined term keeps its added status and keyword tier.
- Names that end in an "-ing" word ("floor sanding", "pipe relining") and
  names that open with an "-ing" or "-ed" describing word ("existing pipe",
  "damaged old pipes") are now found, where the tagger had read those words as
  verbs.
- A phrase that is part of the keyword, or that most pages use on its own, is
  no longer dropped as a piece of a longer name ("hot water" beside "hot
  water system").
- A ranking page whose readable text is under a tenth of what the page shows
  is marked in the list of pages, so you can clear it. Parts of a page marked
  as hidden do not count toward what it shows.

### Running it

- New installs listen on this machine only: `.env.example` now sets
  `OPENOPTIMIZE_BIND=127.0.0.1`, so a fresh install can't be reached from other
  machines until you put a tunnel or reverse proxy in front. An existing install
  whose `.env` has no `OPENOPTIMIZE_BIND` keeps listening as before. To close
  yours, add `OPENOPTIMIZE_BIND=127.0.0.1` to `.env`; leave it out if people
  reach the app from another machine or through a reverse proxy in its own
  container.
- With `OPENOPTIMIZE_VERSION` unset, `compose.yaml` now uses the `latest`
  published release instead of a local `dev` image. A plain
  `docker compose up` keeps whichever `latest` it already has; run
  `docker compose pull` to move to a newer release. If you build from a
  checkout, set `OPENOPTIMIZE_VERSION=dev` in `.env` so your build is never
  tagged `latest`.
- An optional Cloudflare Tunnel service under the `tunnel` profile
  (`docker compose --profile tunnel up -d`) serves OpenOptimize over https
  without opening inbound ports. The install guide has an https walkthrough.
- The Postgres, Node and Python base images now come from Amazon's public
  copy of Docker Hub's official images (`public.ecr.aws/docker/library/`).
  They are the same images. Docker Hub's anonymous download limit kept
  failing builds. Your next `docker compose pull` downloads Postgres once
  under the new address; your data is unchanged. See decision 0035.

### Security

These fix GHSA-7vwr-m6qx-vmwh. See decision 0031.

- Revoking a share link takes effect at once. A draft save, writer's brief
  save or image upload that had already passed the link check when you
  revoked is now refused, instead of landing afterward.
- The Google Docs sidebar's browser access is limited to Apps Script sidebars
  (`https://n-...-0lu-script.googleusercontent.com`), not every Google
  address. `OPENOPTIMIZE_ADDON_APPS_SCRIPT=false` allows only the exact
  origins in `OPENOPTIMIZE_ADDON_ORIGINS`.
- Share links have request limits: per link, with separate budgets for reads,
  saves and image uploads, and per address for links that don't work. The
  settings are in `.env.example`; 0 turns a limit off.
- The visitor's address is read from `X-Forwarded-For` only when the request
  comes from `OPENOPTIMIZE_TRUSTED_PROXY_NETWORKS` (by default loopback,
  private ranges and Docker's networks).
- A brief's image quota is checked under a lock, so uploads sent at once
  can't go past it.

**Upgrading:** if your reverse proxy reaches OpenOptimize from a public
address, add that address to `OPENOPTIMIZE_TRUSTED_PROXY_NETWORKS` in
`.env`. Otherwise sign-in limits count every visitor as the proxy.

## 1.0.0

The first public release. Builder 0.5.2, scorer 0.3.2.

### Briefs

- Enter a keyword, a country and a device, and OpenOptimize reads the pages
  that rank and builds a brief of the terms and structure they share.
- Add "also cover" keywords. Each gets its own search, with the same country
  and device, and its pages feed the same brief.
- Choose which of the found pages a brief reads, before it is built or after.
- Leave a term out of a brief, or add one of your own.
- See the questions and headings the ranking pages use, and add one to your
  draft as a heading.
- Find, sort, rename, duplicate and delete briefs.

### Editor

- Write against a score out of 100 that updates as you type, with the next
  actions that would raise it most.
- Headings from H1 to H6, lists, quotes, tables, links, highlight, code and
  horizontal rules, with find and replace.
- Upload, paste or drop images, then describe, caption, resize and align them.
  Location and camera details are removed from an image as it is uploaded.
- See each brief term marked where you used it, and step through its uses.
- Paste from a word processor or a web page and keep the structure.
- Copy the draft out as rich text, or download Markdown, HTML or Word.
- A light or dark writing page, separate from the app's theme.

### Scoring

- Every number is explained: which pages use a term, how often, how much it
  weighs and the range you are aiming for.
- The same draft always gets the same score. Nothing in the score uses a
  language model, a clock or the network.
- The method is written down in `docs/methodology/`.

### Sharing and accounts

- Send a writer a link that needs no account, to view or to write.
- Invite colleagues with a link, as an owner or a member. No email is sent.
- Reset a password with a link an owner makes, or from the server.
- Sign-in attempts are limited per address and per account.

### Running it

- `docker compose up` runs the app, its worker and Postgres.
- Tagged releases publish an image for amd64 and arm64 to
  `ghcr.io/openoptimize/openoptimize`.
- A user guide at <https://docs.openoptimize.io>.
- Works by keyboard, names its controls for screen readers, and fits windows
  down to tablet width.
- A sample brief that needs no keys, for trying the app or working on the
  code: `python manage.py sample`.

### Not in 1.0

- Writing in Google Docs with the brief beside it.
- A score for AI search.
- Keyword research, Search Console and rank tracking.
- Pages in languages other than English.
- Email of any kind, single sign-on, and https without a reverse proxy of
  your own.
- Phone layouts other than the editor.

These are tracked in the
[After 1.0 milestone](https://github.com/OpenOptimize/openoptimize/milestones).
