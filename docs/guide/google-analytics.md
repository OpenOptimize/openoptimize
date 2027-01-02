---
title: Google Analytics
description: Connect Google Analytics, choose which properties each site uses, and import visits, engagement, key events and revenue.
---

Search Console shows how people find your pages. Google Analytics shows what they
do once they arrive: visits, engagement, key events and revenue. OpenOptimize can
import both.

It asks for read-only access to Google Analytics and the account's email address.
It can't change anything there.

You need Google Analytics 4, and to be an owner or admin here.

## Connect Google Analytics

If you already use the Search Console connection on your own install, first
[turn on two more APIs](#add-google-analytics-to-your-google-keys).

1. Open **Settings → Integrations** and find **Google Analytics**.
2. Press **Connect Analytics** and choose who can use it: every workspace in the
   organization, or this workspace only.
3. Choose a Google account that can open the property in Google Analytics, and
   allow the access. If Google shows a box for Google Analytics, check it.

It's a connection of its own. The account can be the one you use for Search
Console or a different one, and disconnecting one leaves the other.

You can add several accounts. A property two of them can read is listed and
imported once, and if one stops working the other takes over, as for
[Search Console](search-console.md#connect-more-than-one-account).

## Import figures for a site

1. In **Settings → Sites**, press **Analytics** on the site's row, then **Choose
   properties**.
2. Select every property that counts visits to the site, and press **Save
   properties**.

The import starts at once and runs in the background. It brings in everything
Google has, newest day first. You can close the window, or press **Stop** and
continue later: finished days are kept.

A long history can take days. Google limits how much can be read from a property
in an hour and in a day, and OpenOptimize leaves half of that for your other
tools. When it has used its half, it waits and continues by itself.

## See the figures

Open **Analytics** in the site's menu. It is for owners and admins.

- The boxes above the chart are totals for the dates you choose. Press one to draw
  or hide its line, and point at it to read what it counts.
- Under the chart is the same traffic by channel, source, landing page, country,
  device, key event or date. **Share** is each row's part of the whole list.
- Press a channel, source, country, device or key event to see only that. The
  chart changes with it, and the list shows its landing pages or dates. Google
  doesn't split figures two ways at once, so you can choose one at a time.
- Press a landing page to see its visits over time and where they came from. If
  it's one of the site's pages, **Optimize** starts a brief for it.
- **Export** downloads the whole list as a CSV file.

The two newest days are dotted. Google is still finishing them, so they aren't in
the totals.

A dash means unknown, not zero. Revenue is unknown when the connected account isn't
allowed to see it, or when the dates have more than one currency.

### See visits from AI tools

Under the chart, press **AI tools**. It lists the visits that followed a link in an
answer from ChatGPT, Perplexity, Gemini, Claude, Copilot and others.

- Press a tool to see its landing pages and its visits over time, or **See all AI
  tools over time** for all of them together.
- Ads in AI tools aren't counted.

The real number is higher. Apps and copied links often don't say where a visit came
from, so Google counts those as Direct. Google puts visits from its own AI Overviews
and AI Mode in Organic Search, and doesn't say which they are.

## Find missing pages people land on

On **Analytics**, press **Pages not found**. It lists the addresses people opened that your
site has no page at, the most viewed first, with where they came from.

- **Probably invented by** an AI tool means the tool sent someone to an address your site was
  never seen to have.
- **Has been a page here** means the site has had a page at this address. If the page still works, its title only
  sounds like a missing one.
- **Closest page** is the page of yours with the most similar address. Check it, then
  redirect the old address to it on your website. OpenOptimize doesn't change your site.
- **Export** downloads both addresses side by side, to start a list of redirects from.

Google Analytics doesn't say that a page was missing, so this goes by the page's title,
such as "Page not found". If yours says something else:

1. Open an address your site doesn't have, and copy a few words from the browser tab.
2. Press **Change which titles count**, add them on a line of their own and press **Save**.

Google is then asked again for every day, which can take a while.

## See visits beside search

With Search Console connected too, owners and admins also see these figures there:

- **Pages** has columns for sessions, key events and revenue. Press a heading to put
  the list in that order. **Columns** hides them.
- Open a page to see its visits under its searches, and where they came from.
- On **Search Console**, press **Google Analytics** to put a second chart under the
  first, on the same days. This browser remembers.

These are visits from everywhere, not only from Google Search, and Google never says
which search a visit or a key event came from. The two sources also start their days
at different times, so clicks and sessions never match exactly.

If Google Analytics is missing any of the days, the screen says how many and compares
nothing. The second chart is hidden while you filter the first, as Google Analytics
can't be filtered the same way.

## New days are imported automatically

From the first import on, OpenOptimize looks for new days every six hours. Google
can change a day for up to 12 days, so the last three are fetched again each time,
and the others once a day. You can press **Import** at any time to do it now,
here or on the site's **Analytics** screen.

To turn this off for a property, clear **Import new days automatically** in the
window. If other sites use the property, it changes there too.

If new days stop coming in, the site's row in **Settings → Sites** says why and
what to do.

## Get alerts

Each time new days come in, OpenOptimize looks for:

- **visits that fell** well below a usual week;
- **key events that fell** in the same way;
- **Google Analytics that stopped counting**, such as when the website lost its Google tag;
- **imports that stopped**, such as when the Google sign-in ended.

Google needs up to two days to count a day, so a problem shows about three or four days after
it starts. Falls that could be chance, and ones that come every year, are left out.

## What is counted

- **Sessions** are visits. A visit belongs to the page it began on, its landing
  page. A site counts the visits that began on its own pages, so one property can
  feed several sites.
- **Key events** are the actions you marked as important in Google Analytics,
  such as a form sent. Google can share one between visits, so a page can have
  half of one.
- **Revenue** is in the property's own currency.
- **People** are counted for each day. The same person on two days is counted on
  both, so days are never added up into a number of people.
- Days are in the property's own time zone. Search Console uses California's, so
  the same date covers slightly different hours in each.
- If two of a site's properties count the same website, each day comes from the
  one with more visits. Nothing is counted twice.

Clicks in Search Console and sessions here won't match. One click can lead to no
visit, when someone leaves before the page loads or turns down tracking, and one
visit can include several clicks.

## What Google leaves out

Open **What is imported** in the window to see how many days there are of each
kind, and on how many Google:

- **estimated from a sample**, which it does on very busy properties;
- **held back small numbers**, so nobody can be recognized;
- **combined the smallest rows** into one, on days with a great many pages.

It says so too if **revenue is unknown**, because the connected account isn't
allowed to see it. Connect an account that is, and those days are filled in at the
next import.

People who turn down cookies or block tracking may not be in Google Analytics at all.

Google sometimes can't name the page a visit began on. Those visits are in no
page's figures, and the window says how many there were.

## If something is wrong

| What it says | What to do |
| --- | --- |
| Google Analytics is not connected any more | [Connect it](#connect-google-analytics) again |
| An API is off | [Turn on both APIs](#add-google-analytics-to-your-google-keys) |
| The account can't read this property | Give the account access in Google Analytics, under **Admin → Property access management**, or connect one that has it |
| Google refused this server's keys | The person who runs the server [checks the keys](search-console.md#add-google-keys-to-your-install) |
| Google didn't answer | Press **Import** later. It continues from where it stopped |

## Keep or delete what was imported

Taking a property off a site, deleting the site or disconnecting Google keeps what
was imported. **Settings → Sites** lists it under **Kept Google Analytics
history**. Choose the property again on any site to use it.

To delete it for good, press **Delete** there and type the property's name. This
can't be undone. You can only import it again while the property still exists in
Google Analytics and a connected account can read it.

## Add Google Analytics to your Google keys

This is done once, by whoever runs the install. If it has no Google keys yet,
[make them first](search-console.md#add-google-keys-to-your-install). Then, in the
same project in the [Google Cloud console](https://console.cloud.google.com/):

1. Under **APIs & Services → Library**, find **Google Analytics Data API** and press
   **Enable**.
2. Do the same for **Google Analytics Admin API**. It lists your properties.
3. Open **Google Auth Platform → Data access** and add the scope
   `https://www.googleapis.com/auth/analytics.readonly`.

You don't need new keys or to restart anything. It's free. If one of the two APIs is off,
**Settings → Integrations** says which, with a link to turn it on.

## Use the figures somewhere else

You can read the same figures through the [API](api.md#read-google-analytics), or have an AI
agent read them with the [MCP server](api.md#use-it-from-an-ai-agent-mcp).
