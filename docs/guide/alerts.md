---
title: Hear about changes on your site
description: Alerts for pages and searches that fall, rise or stop appearing in Google, and how to choose what you hear about.
---

**Alerts**, under your site's name in the menu, tells you when something changes in your Search Console figures. The checks run each time new
figures come in. They're for owners and admins, once Search Console is [connected](search-console.md).

The number in the menu is how many are open, leaving out good news.

## What you hear about

- **Clicks fell** and **Impressions fell**: the last 7 days are well below a usual week.
- **Pages losing clicks**: a page has far fewer clicks than in its best 28 days of the six months before.
- **Pages that stopped appearing**: a page shown every week is no longer shown.
- **Pages rising fast**: a page has far more clicks than in the weeks before.
- **Searches that left the top** and **Searches that entered the top**: your site's average position for a search left or reached the top 10.
- **What crawlers do**, on a site that sends its server's log: one stopped crawling, more get errors, or an AI crawler is blocked. See
  [Crawlers](crawlers.md).
- **Import stopped**: your Google account needs reconnecting, or imports aren't bringing anything new.

Changes that could be chance are left out. So are dips that came at the same time last year, when your figures go back that far. Days missing from your
figures are never counted as a fall.

## Read an alert

Open one to see what changed, a chart, and the pages or searches behind it. When the day it began is known, the chart is shaded from there. Your notes and the pages you published are [marked on it](changes.md), so you can see what changed around that day. A gap is a day
without figures. The question mark says how it was worked out.

- **Optimize** builds a brief for a page, and **Continue** opens the one it has, as in [Pages](site-pages.md#start-work-on-a-page).
- A page's title opens it in **Pages**. A search opens in **Search Console**.

![Alerts: a list of what changed, and beside it one alert with a chart and the pages behind it, each with an Optimize or Continue button.](./images/site-alerts.webp)

Pages or searches that changed in the same week share one alert.

## Deal with it

- **Resolve** when you've dealt with it. It opens again if it's still there in 4 weeks.
- **Snooze** to hide it for 1, 2 or 4 weeks.
- **Dismiss** when it isn't a problem. You won't hear of it again unless it has been over for a week and comes back.

You can select several at once. An alert also resolves by itself when the figures recover. Choose **Resolved**, **Snoozed** or **Dismissed** at the
top of the list to see those.

With more than one site, **All sites** shows every site's alerts in one list.

## Choose your checks

Open **Settings** at the top of **Alerts**. Turn each check on or off, and change its limits, for that site. A higher minimum means fewer alerts.
**Waiting** means a check can't answer yet, and says why.

## Set up your own

Choose **New alert** in **Settings** to watch something in particular, such as clicks to one part of the site, or impressions for one search.

1. Choose a figure, then how far it has to fall or rise, or a limit it has to pass, and over how many days.
2. Add filters to watch only some pages, searches, countries or devices. All of them have to match.
3. Look at the last 90 days below. It shows how many alerts you'd have had, and when. Change the limit until that's about right.
4. Save. If it holds now, an alert opens within a few minutes.

If small numbers set it off, raise **Minimum impressions**. Turn an alert off with its switch, or choose **Edit** to change or delete it. Changing what it watches ends
its open alert and starts again.

## Get alerts by email, Slack or webhook

Under **Send alerts to** in **Settings**, choose **Add**.

- **Email** goes to someone who can see alerts. Your server needs [email set up](install.md).
- **Slack** needs an [incoming webhook address](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) for the channel. It's kept encrypted and never shown again.
- **Webhook** uses one from [API and webhooks](api.md). It gets an `alerts.changed` event.

Choose right away, daily or weekly, and which levels to send. Everything new comes in one message, which also says when an alert is over. **Test** sends a message now. If one can't be
sent, the reason shows here, and the alerts go with the next message. For a webhook, see its deliveries under **API and webhooks**.

### Weekly summary

Tick **Weekly summary** for clicks and impressions against the week before, the pages and searches that rose or fell, open alerts, and what you sent to your website. It can come
beside alerts or alone: tick no alerts for that. You're still told when an alert you've already heard of is over.

It covers the last seven days Google has finished with, and the dates are in the message. If a day is missing, it says so and doesn't compare. Pages and searches are listed only when their clicks
moved by more than chance.

To stop, follow the link at the end of any message and turn it off.

## Read alerts from somewhere else

Your own tools can read alerts through the [API](api.md#read-a-sites-alerts), and an AI agent through the [MCP server](api.md#use-it-from-an-ai-agent-mcp).
Ask it "What needs a look on our sites?", and it says what changed and which checks couldn't answer.
