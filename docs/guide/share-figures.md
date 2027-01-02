---
title: Share a site's figures
description: Send a link to a site's figures, build a report, turn any chart into a picture, and any list into a spreadsheet.
---

## Send a link

A link shows some of one site's figures to anyone who has it, with no account. Only owners and admins can make one.

![What someone with a link sees: the site's name and dates, four totals, a chart, and a list of queries that can be searched and sorted.](./images/shared-figures.webp)

1. On **Overview** or **Search Console**, select **Share**, then **Send a link**. The link starts with the dates, country and device on screen, and with your "contains" and "doesn't contain" filters on queries and URLs. Other filters can't go in a link yet, nor can filters joined by "or". The form lists any it left out, as the link then shows more than your screen. Your search, a position band and **Growing** or **Declining** are left out and listed too.
2. Say who it is for. Only your team sees that.
3. Choose what to show, which figures, and the dates.
4. Under **Limit to**, keep the link to one country or device, or to queries or URLs that contain something. For example, leave out your brand name, or show only `/blog/`. People see the text you limit it to. For what you leave out, they see only that something is.
5. Add a password or an end date if you want one, then select **Create link**.

| Choice | What it does |
| --- | --- |
| Let viewers change the dates | Lets them look at any dates you have figures for |
| Needs a password | Nothing shows until they give it, not even the site's name. Send it separately. |
| Link expires | The link stops working at the end of that day |
| Show "Made with OpenOptimize" | A small mark at the foot of the page |

People with the link can sort and search the lists, open the public pages in them, and make a picture of the chart. They can't see anything
you didn't choose, or any other site, people, settings, costs or briefs.

**Shared links** in the menu lists every link, with who made it and when it was last opened. Select **Change** to change what a link shows without
sending a new address. Select **End** to stop it at once. A link that has ended can't be brought back.
A link keeps working when the person who made it leaves, until you end it.

## Build a report

A report puts figures, lists and your own notes on one page. Only owners and admins can build one.

![A report: its title and dates, four headline figures, a note, a chart and a list of queries.](./images/site-report.webp)

1. On **Overview** or **Search Console**, select **Share**, then **Build a report**.
2. Give it a title, and add the sections you want. Use the arrows to put them in order. **Notes** is for your own words.
3. Choose the figures, dates and limits. They count for the whole report.
4. Choose where its figures come from:
   - **Live**: they are worked out each time someone opens it, and follow the dates.
   - **Snapshot**: they stay as they are when you save. You can still change the notes, headings and order. Changing the dates or limits works them out again.
5. Select **Build report**.

**Queries that rose** and the lists like it need clicks, and a comparison of the same length. **What was published** lists only what was sent to WordPress with OpenOptimize.

On the report, select **Share** to send it as a link, with a password or an end date if you want. A link always shows the report as it is now, so what you change shows there too.
Select **Print** to print it, or to save it as a PDF from your browser's print window. If the browser adds its own date and address to each page, turn off
**Headers and footers** there.

### Email it on a schedule

When you share a **Live** report, tick **Email it on a schedule** and add up to 10 addresses. Choose a day of the week or of the month. The 4th is a good day for a monthly report:
Google's figures are two to three days late.

Each person gets their own email with the link, not the figures. They can stop their emails from the last line of it, and you can't add them to that link again. In **Shared links**, an
envelope beside a link says when the next email goes, or why the last one didn't. Select **Change** to change who gets it.

This needs [email set up](./people.md) on your install. The form says so if it isn't.

All of a site's reports are under **Share**, then **Built reports**. Deleting one ends its links.

## Add your own name, logo and color

In **Settings**, select **Branding**. What you set is shown at the top of every link to a site's figures and every report, the ones you already sent too. Owners and admins can change it.

- **Logo**: a PNG, JPEG or WebP under 1 MB. One with no background looks best. A dark logo gets a white tile behind it on the dark theme, and a light one a dark tile on the light theme.
- **Color**: used for the line under your name and for clicks in charts. If it is too faint to read, a darker or lighter shade is used there.

A link with a password doesn't say whose it is until the password is given. "Made with OpenOptimize" has its own switch on each link and report.

## Copy a chart as a picture

Every chart of a site's figures has a picture button beside it, on Overview, Search Console, and the panels for one page
or one query.

![A chart as a picture: clicks and impressions for Example, with both sets of dates, how each changed, and a small Made with OpenOptimize mark.](./images/chart-picture.webp)

1. Set the dates, comparison and filters on the screen first. The picture shows what the chart shows.
2. Select the picture button.
3. Choose a **shape**, a **style**, and **light** or **dark**. Change the title if you want to.
4. Select **Copy** and paste it, or **Download** to save a PNG.

| Shape | For | Pixels |
| --- | --- | --- |
| Slide | Presentations and screens | 1920 × 1080 |
| Square | Social posts and messages | 1600 × 1600 |
| Tall | Social posts on a phone | 1280 × 1600 |
| Wide | Documents and emails | 2000 × 840 |

- **Hide the site** leaves out the site's name and icon. In a picture of one page or one query it replaces the title too, because that can
  name the site. Filters show as "Filtered", unless they are only by country or device. A title you write yourself stays as you wrote it.
- **Made with OpenOptimize** is a small mark in the corner. Turn it off if you don't want it.

Your choices are kept in this browser for next time. The picture is made in your browser, and nothing is sent anywhere.

Copying needs OpenOptimize to be on https or on your own computer. Anywhere else, use **Download**.

## Export a list

**Export** gives you a whole list as a file for a spreadsheet: every row that matches your search and filters, not only the page of them on screen.

| List | Where to find it |
| --- | --- |
| Queries, pages, countries, devices and dates | **Export** on Search Console |
| Every page of the site | The three dots on Pages |
| Pages to optimize, and content ideas | **Export** on Opportunities |
| Every query one page is found for | **Export** in the page's panel |

- **Excel** has the list on one sheet, ready to sort and filter, and an **About** sheet with the site, the dates, your filters and anything that is missing.
- **CSV** opens anywhere. The same details are under the rows, after an empty line.

With a comparison on, clicks, impressions, CTR and position have a second column for the earlier dates. The queries of a single page come without one. An empty cell means the figure isn't known. It never means 0.

In a CSV, an apostrophe is put before text that starts like a formula, such as `=` or `-`, and after a semicolon inside a text when that comes next. A spreadsheet can't run it then.

There is no export straight to Google Sheets. That would need more access to your Google account than OpenOptimize asks for. In Google
Sheets, choose **File**, then **Import**, and pick the Excel file.
