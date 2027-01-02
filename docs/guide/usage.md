---
title: Usage and budget
description: See what searches, AI answers and page fetches have cost, by brief and by person, and set a monthly budget.
---

Building a brief pays for searches and AI answers, and sometimes for a page
that can only be read through the paid page service. **Settings → Usage and
budget** shows what that has cost, in US dollars. Only an owner or admin can open it.

![Usage and budget in Settings: December 2026 so far with its split into search, AI answers and pages, the monthly budget and what is left, then the cost of each brief.](./images/usage.webp)

## What is counted

Every paid call is recorded when it is made, against the brief it was for and
the person or access token that started it:

- **Search**: the search results for each keyword, and the deeper search when
  the first results are thin.
- **AI answers**: what ChatGPT, Gemini and Google's AI Mode say about the main keyword.
- **Pages**: a page that a plain request could not read, on a site of yours or a
  ranking one, fetched through the
  paid page service. Reading a page directly costs nothing.
- **AI search score checks**, listed with AI answers: about 1 US cent each, and about
  3 more for the first on a brief, which also checks the ranking pages.

With a Google key, the text sent to Google is shown as **units** of 1,000
characters. Google does not report what a call cost, so it is **not in the
totals, the estimates or the budget**. Check it in your Google Cloud billing.

A search, answer or page that was already saved is used again and costs
nothing. It is still listed, as a saved call, so you can see how much the
saving did.

The figures are what the providers reported for each call. Your provider's
own dashboard is the authority on what you are billed.

## See it

- **The month so far**, such as **December 2026 so far**: the total, split by kind, and how many calls were
  made and how many were saved.
- **By brief**: what each brief cost this month. A brief deleted since keeps
  its cost, marked as deleted.
- **By person**: what each person cost, with work started through an API
  token listed under the token and the person who made it.
- **Earlier months**: the total for each of the last 12 months. Choose a month
  to see it in full.

Months run from the first of the month in UTC.

A brief's own cost, everything its builds and imports have cost, shows in the
**⋯** menu above the brief.

## Set a monthly budget

A budget is off until an owner sets one.

1. Open **Settings → Usage and budget**.
2. Under **Monthly budget**, enter an amount in US dollars and choose **Save**.

To remove it, choose **Turn off**.

With a budget set, OpenOptimize checks before anything that costs money starts:
building or rebuilding a brief, finding its pages, changing its terms in a way
that rebuilds it, importing a page into a draft, checking a draft's AI search
score, and reading, scoring or optimizing a site's pages. If what has been spent
this month plus the most that work could cost would go over the budget, you see
the estimate and what is left before anything starts:

- an **owner** or **admin** can choose **Go ahead**;
- anyone else is told to ask one of them to go ahead or raise the budget.

The estimate is the most the work can cost. Saved results cost nothing, so it
usually costs less.

Work that has started always finishes. If a build starts under the budget
and ends over it, it is not cut off; the next build asks first. Nothing is
ever stopped part way or refused without telling you why.

Next: [API, webhooks and agents](api.md).
