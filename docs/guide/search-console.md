---
title: Google Search Console
description: Connect a Google account so OpenOptimize can read your Search Console figures, and the steps to add Google keys to your own install.
---

OpenOptimize can read a Google account's Search Console data. It asks for
read-only access to Search Console and the account's email address, and nothing
else: it can't change anything there, and can't read your email, files or Google
Analytics.

Connect an account first, then choose which properties each of your sites uses
and import their figures.

## Connect Google

You need to be an owner or admin. If the screen says the install has no Google
keys, someone has to [add them](#add-google-keys-to-your-install) first.

1. Open **Settings → Integrations** and find **Google Search Console**.
2. Press **Connect Search Console** and choose who can use it: every workspace in the
   organization, or this workspace only. Use the second for a client who shares
   their own Google account.
3. Choose a Google account that can already see your sites in Search Console,
   and allow the access. If Google shows a box for Search Console, check it.

If Google says it **hasn't verified this app**, that is about the keys your own
install uses, not about your data. If you or your team made them, choose
**Advanced**, then go on to the app.

The screen shows each account's address, who connected it and when. One
connected before OpenOptimize asked for the address says **Google account** until
you reconnect it.

Under them is every property the accounts can read, with the sites that use each
one. **Create site** beside a property nobody uses opens the form for a new site,
filled in from the property.

![Integrations in Settings: Google Search Console connected, a list of its properties with the site that uses each or a Create site button, and a connected WordPress site below.](./images/integrations.webp)

### Connect more than one account

Press **Add account** to connect another. Use this when different people can see
different sites, or so imports carry on when someone leaves.

- A property that several accounts can read is listed once and imported once. You
  don't choose which account reads it.
- If an account stops working or can't see a property any more, another that can
  takes over by itself. Finished days are kept.
- An account that comes back doesn't take its properties back.
- If no account is left that can read a property, it says **Not updating**. Its
  history is kept, and imports carry on once you connect an account that can.

## Import figures for a site

A site [added from a property](sites.md#add-a-site) is importing already, unless you
chose not to when [adding several at once](sites.md#add-several-at-once). That one has
its property already: press **Search Console** on its row and go to step 3. For any other:

1. In **Settings → Sites**, press **Search Console** on the site's row, then
   **Choose properties**.
2. Select every property that holds the site's pages. Those that look like part of
   the site come first.
3. Choose how far back to go, up to the 16 months Google keeps, and press
   **Import**.

The import runs in the background. You can close the window, or press **Stop** and
continue later: finished days are kept, and only missing ones are fetched. It goes
in two steps:

1. **Web search**, newest day first. This is what OpenOptimize uses now, and it's ready
   as soon as this step ends.
2. **Everything else** Google has, oldest day first, because Google deletes a day
   after 16 months. This step is the longer one.

A big site can take many hours, because Google limits how much can be read at once.
When it asks for a pause, the import waits and continues by itself.

The window says which days you have. Google's final figures usually run two or three
days behind, and sometimes longer.

The days since are **provisional**. Google gives early figures for them, for the property and
its pages but not its searches, and can still change them. The window says which dates those
are. They are fetched again after each import and replaced once Google's final figures are in.
No total, ranking or page figure counts them, and a workspace export leaves them out. If
imports stop, they are deleted after two days.

### New days, from then on

Once you have started a first import, new days are imported automatically. OpenOptimize asks
Google about every six hours which days are final, for each kind of search, and fetches
the ones you don't have. Any missing day is fetched too, as far back as you last chose or
further.

- **Import new days automatically** in the window turns it off or on for one property. If
  several sites use the property, it changes for all of them.
- **Stop** ends only the import under way. The next one still runs, within about six hours.
- It uses the connected Google accounts, whoever started it, so it continues when that
  person leaves. Any owner or admin can turn it off.
- An automatic import gives way to anyone's own import or page reading waiting for its
  turn. It never holds up a brief.
- After an upgrade from a version without this, it is on for every property you had
  already imported.

### When figures stop coming in

The site's row in **Settings → Sites** says so, with the last finished import and
the next try:

| What it says | What to do |
| --- | --- |
| Google isn't connected | [Connect Google](#connect-google) again |
| Google no longer accepts the account | Press [Reconnect](#when-it-says-reconnect), or [add another account](#connect-more-than-one-account) that can see the property |
| The account can't read this property | Give the account access in Search Console, or connect one that has it |
| The install has no Google keys, or Google refused them | Whoever runs the install [checks the keys](#add-google-keys-to-your-install) |
| Google has given no final figures for a long time | Nothing is wrong here: see whether Search Console itself shows newer days. A day that is only a little late is never reported |
| No import has finished for some days | Press **Import** (**Stop** first if one is under way). If that doesn't start, check the server's worker is running |

Once it's fixed, the next automatic import fetches the days that were missed. Google keeps
16 months, so there's time, but nothing is sent by email: look here now and then.

### What is counted

- For each page and day: clicks, impressions and average position. The same again
  for each search, by country.
- A **whole-domain** property is cut down to what the site covers, so one can feed
  several sites. It is imported once.
- A page in two of the site's properties is counted once, from the narrower one.
- Google leaves out searches that very few people make. Page totals still
  include them, so a page's searches add up to less than its total. So do its figures by
  country or device: Google leaves rare searches out of those too.
- Each day's pages are checked against Google's own total for the day. If they come to far
  less, the window says on how many days. For web search, the next two imports ask for them again.
- Days imported before version 1.7.0 can lack rare searches, so clicks and impressions
  are too low. The window says how many there are. Press **Import**, going back far enough, and they
  are read again. For days older than 16 months, what you have is kept as it is.
- Google gives out up to 50,000 rows a day for each kind of search. On a bigger
  site the smallest rows are missing, and the window says on how many days. Adding a
  property for just a section in Search Console gets more of them.

### What else is imported

These are kept so you don't lose days Google deletes. The
[Search Console screen](#look-through-the-figures) shows most of them, and they are never added to the totals above. Open **What else is
imported** in the window to see how many days there are of each.

| Kind | What is kept |
| --- | --- |
| Web search | The property's own daily totals, by country and device. Searches of the whole property, by country and by device. Pages by country and device. Searches for each page by device, and by country and device together. How a page appeared, such as with a review snippet, by country, device and search. Branded and other searches. Totals and pages by hour. |
| Generative AI in web search, multimodal search and Discover | Daily totals, pages, and pages by country and device where Google has them, from 18 May 2026. Searches too, if Google gives them. |
| Image and video search, and the News tab | The same as web search |
| Multimodal search | The same, without branded and other searches |
| Discover | Daily totals, pages, pages by country, how a page appeared, and hours |
| Google News | Daily totals, pages, pages by country and device, how a page appeared, and hours |

- The property's own totals are the ones that match the chart in Search Console.
  Adding up pages gives more impressions, because two pages in one result
  count twice. Searches of the whole property match its list of queries the same way.
- Pages split by country, device, hour or search leave out rare searches, so they add up to less than
  the page's total. How a page appeared can too.
- Totals of two properties are never added together, as they can hold the same pages. A
  property's own totals stand for a site only when it covers exactly what the site covers.
  Otherwise the site's figures are added up from its pages.
- Google keeps hours for about 10 days, so they build up from the day you first import. They
  can't be filled in for earlier days.
- Google tells branded searches apart only for whole sites with enough searches, from
  21 February 2026. For other properties there are none.
- Google gives no position for Discover, Google News or generative AI.
- Google's generative AI figures are already part of its overall ones, so don't add
  them together.
- If Google cuts one kind short, refuses it or doesn't answer, the window says which.
  The others are still imported. If Google refuses the web pages and searches everything here
  is built on, or stops answering, the import stops and says why. **Import** asks again.
- If you imported before this was added, the automatic import fills in the rest for the days
  you have. The first one can take hours. To go further back, press **Import** with
  **16 months**.

It takes room: a busy site with 5,000 pages can need 20 GB or more for 16 months of each
property. A small site needs far less.

### How the figures are used

- The window shows the site's clicks and impressions over the last 28 days of
  data.
- A page that gets clicks but isn't in your sitemap is added to the site's pages,
  unless the site's path rules leave it out. It stays while it had a click in the
  last 90 days of data.
- **Addresses that match no page** are listed with their figures and the reason,
  such as no clicks, or left out by your path rules.
- The searches a page is found for suggest its
  [target keyword](site-pages.md#set-the-target-keyword). None of these figures change a
  content score.

Pages are matched once the web search figures are in and any other imports and page reading
have had their turn.

## Look through the figures

**Search Console**, under the site's name in the menu, is laid out like Google's own report.
It's for owners and admins.

![The Search Console screen for a site: total clicks, impressions, CTR and position above a chart with the dates before dashed, and a table of queries with their clicks, impressions, CTR and position.](./images/site-search-console.webp)

- **The chart** shows total clicks, total impressions, average CTR and average position. Select one to turn its line
  on or off. The dates you compare with are dashed in the same color. Point at the chart, or select it and use the arrow keys, to read a day.
  What changed on the site is [marked along its foot](changes.md).
- **A dotted end** is days Google may still change. They aren't in any total, and are never compared.
- **A gap** is a day with no figures. Longer periods are drawn by the week.
- **Search type** is in Google's words. A type is listed once your site has had any figures for it. **Generative AI** sits
  under the type it's part of, so don't add the two up.
- **Country** and **Device** change the chart and the table together.

- **Filters** changes them both too. See [Filter the figures](#filter-the-figures).

The table under it lists **Queries**, **Pages**, **Countries**, **Devices** or **Dates**:

- **Growing** and **Declining** sort by clicks gained or lost. They need dates of the same length to compare.
- **Any position** narrows queries to the top 3, 4 to 10, 11 to 20 or lower, with how many there are of each.
- Select a query to see its own chart and the pages Google showed for it. Select a page for the same details as on
  [Pages](site-pages.md#look-closer-at-one-page), or a country or device to see only that.
- **Optimize** and **Continue** work as they do on Pages. Beside a query, they're for the page that got the most from it.
- **Export** gives you the whole table as you've filtered it.

Some lists add up to less than the total, because Google anonymizes rare queries. The screen says how many clicks
are behind them. Google gives no queries for generative AI or multimodal search, and no position for generative AI.

### Filter the figures

Select **Filters**. The buttons at the top add a filter with one press, such as **Questions**, **Long searches** (five words or more)
or **Position 4 to 20**. Questions, buying words, comparisons and "near me" are found by fixed lists of English words.

- **Add filter** takes a query, URL, country, device or figure. Text can contain, start with, end with or be something, or be in a
  list you paste, one on each line.
- **Match** says whether all of the filters have to hold, or any of them. **Add group** puts some together: a country,
  and either of two words.
- **Matches regex** takes a pattern written much as in Search Console. It says so when it can’t read one. `^how|^what` finds queries that start with either word.
  Capitals don't matter unless it starts with `(?-i)`. Patterns can't look ahead or behind.
- A URL can be typed whole or as a path, such as `/shop/`.

Two things to know when you read the figures:

- **A filter on queries leaves out the searches Google anonymizes**, so its totals are lower than the real ones. A filter on pages alone doesn't.
- **A filter on clicks, impressions, CTR or position picks rows of the list.** The chart stays as it was.

Filters are in the page's address, so you can bookmark a view or send it to someone.

To use the same filters again, select **Save these filters** and give them a name. Only you can see them unless you tick **Share with the
workspace**. Saved filters are at the top of **Filters** on every screen of the site that can use them. Change the filters after choosing one, and
**Update** saves the change. Whoever saved a shared filter can change or delete it, and so can owners and admins.

If the site's property covers exactly what the site does, the totals are Google's own. If not, they're added
up from its pages, so impressions can be higher than in Google's chart.

### See branded searches apart

People who search for your name already know you. To see how the site does with everyone else, open **Search Console** and select
**Branded** beside the other lists. Only owners and admins can.

1. Select **Brand words** and add what people call the site, one on each line. The site's name and address are suggested.
2. Check the searches underneath. They are the ones your words find in the last 28 days.
3. If one of your words is also an everyday word, add the searches it shouldn't find to **Never count searches with**.
4. Select **Save**. It counts for every day at once.

A word of five letters or more also counts with one letter wrong, missing, added or swapped with the next, but the first letter must
be right. Shorter words must be exact, and so must names of more than three words. A name of several words is also found with its words joined, or with a hyphen between them.

You then see two answers side by side:

- **By your brand words** covers every day you have. Google anonymizes some searches, and nobody can say whether those are branded, so they have
  a row of their own.
- **By Google** starts on 21 February 2026, and only for a whole property with enough searches. It counts anonymized queries too. Google doesn't
  say how it decides, and you can't change it.

The two differ because they count different things. Use yours to filter and to look back, and Google's to check it.

Select **Branded** or **Not branded** to see those queries. **Filters** has the same two buttons on every screen of the site that uses queries.

### See how much Google anonymizes

Google counts rare searches in your totals but doesn't name them. To see how many, open **Search Console** and select **Anonymized**.

- **The share** is the part of your clicks or impressions with no search named. At 40%, lists of queries and filters on queries
  cover the other 60%. The higher it is, the less those lists say about the site as a whole. Totals and page figures aren't affected.
- **The chart** shows the share over time. It breaks on days with no clicks to share, and on days that can't be measured because a part isn't imported or Google
  gave only the top rows. Those last are counted under the chart and never as anonymized.
- **Pages with the most anonymized** are the ones whose lists of queries leave out the most. Select one to find it in the list of pages.

Clear any filter on queries first, because it only finds searches Google names. With a country or a device chosen, there is no answer for single
pages: Google leaves anonymized queries out of those figures.

## Stop importing, or delete the history

What you have imported stays until you delete it. Google only keeps 16 months, so older
days may be nowhere else.

| You | New days | What was imported |
|---|---|---|
| Turn off **Import new days automatically** | Stop | Kept |
| Disconnect Google, or lose access | Stop, with a warning on the site | Kept |
| Take a property off its last site, or delete that site | Stop | Kept, unless you choose **Delete the history** |

If the connection was lost, connect again with any Google account that can read the
property. It continues from what you have and fills in the days it missed, if Google
still has them. If the site then says the account can't read the property, open
**Choose properties**, select it and save.

History that no site uses is listed in **Settings → Sites** under **Kept Search Console
history**. To use it again, open **Search Console** on any site in the workspace, press
**Choose properties** and select it. It works even while Google is disconnected.

To delete it, press **Delete** in that list. You have to type the property's name. It is
deleted at once and can't be brought back: Google can only give you the last 16 months
again.

## When it says Reconnect

Google has stopped accepting that account. Press **Reconnect**, choose the same
account and allow the access again. If someone has left, press **Remove** instead,
once another account covers their properties. It happens when:

- the Google client is in **testing**, where every connection ends after 7 days
  (see [below](#testing-or-in-production));
- someone removed OpenOptimize in the Google account;
- the connection wasn't used for 6 months;
- a Google Workspace admin blocked the app;
- the server's [encryption key](install.md#the-encryption-key) changed.

## Disconnect

Press **Disconnect** beside the account. The screen first says which account takes
over each property, or that new figures will stop. OpenOptimize then deletes its
access and tells Google to end it. If Google can't be reached, the screen says so: remove OpenOptimize from
[your Google account](https://myaccount.google.com/connections) yourself.

Google can end access for the whole account at once. So if the same Google account
may be connected somewhere else on the install, OpenOptimize only deletes its own
access and leaves the rest working. To end all of it, remove OpenOptimize from
your Google account.

Deleting a workspace deletes its connection from OpenOptimize without telling
Google. Disconnect first if you want the access ended there as well.

## Add Google keys to your install

This is done once, by whoever runs the install. It's free. Google moves these
screens around now and then, so a name may differ slightly.

1. Open the app at the address people use, go to **Settings → Integrations** and copy
   the **redirect address**. It looks like
   `https://briefs.example.com/api/google/callback`. Google needs `https`,
   except for `localhost`, and refuses a bare IP address.
2. Open the [Google Cloud console](https://console.cloud.google.com/) and make
   a project, such as "OpenOptimize".
3. Under **APIs & Services → Library**, find **Google Search Console API** and
   press **Enable**.
4. Open **Google Auth Platform** and fill in the app name and contact email.
   For **Audience**, see the next section.
5. Under **Data access**, add the scopes
   `https://www.googleapis.com/auth/webmasters.readonly`, `openid` and
   `.../auth/userinfo.email`.
6. Under **Clients**, create a client of type **Web application**. Paste the
   redirect address into **Authorized redirect URIs**, exactly as copied.
7. Copy the client ID and client secret right away: Google shows the secret
   once.
8. Put both in `.env`:

   ```
   OPENOPTIMIZE_GOOGLE_CLIENT_ID=
   OPENOPTIMIZE_GOOGLE_CLIENT_SECRET=
   ```

9. Restart with `docker compose up -d`, then connect. A new redirect address
   can take from five minutes to a few hours to work at Google.

If people open the install at more than one address, add a redirect address for
each. If you run your own proxy in front, leave the query out of its log for
`/api/google/callback`: it holds a one-time code from Google. OpenOptimize leaves
it out of its own logs.

Keep the secret as you keep your other keys. Google deletes a client that
hasn't been used for 6 months, after an email.

### Testing or in production

What you choose under **Audience** decides how long a connection lasts.

| Choice | Who can connect | How long it lasts |
| --- | --- | --- |
| **Internal** (Google Workspace only) | People in your Google Workspace | Until it's removed |
| **External**, in **testing** | Up to 100 people you list | **7 days**, then Reconnect |
| **External**, in **production** | Anyone with a Google account | Until it's removed |

- **Internal** is simplest if everyone who connects is in your Google
  Workspace.
- Otherwise choose **External** and press **Publish app**. You don't have to
  send it to Google for checking when fewer than 100 people will connect: they
  see the "hasn't verified this app" screen and go on past it.
- **Testing** is fine for a trial. A connection made in testing still ends after
  7 days if you publish later, so reconnect once after publishing.
- Google may also offer a **personal** app, which only the account that made it
  can connect. It lasts, but the choice can't be changed later.

Next: [See how a site is doing](overview.md).
