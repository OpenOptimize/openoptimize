# 0234: A report's link can be emailed on a schedule

**Status:** accepted (2026-12-31). Refs #80. Builds on [0020](0020-people-and-accounts.md), [0082](0082-work-that-comes-round-again.md) and
[0233](0233-reports-on-a-site.md).

## Context

A live report follows its dates, but nobody knows there is something new to read unless they open it.

## Decision

**An email holds the report's link, and none of its figures.** So the link's password, end date and off switch still count after it is sent, and a forwarded email shows no more
than the link does. It names the report and the site. When the link has a password it names neither, as the link itself says nothing before the password.

**It belongs to a link**, set where the link is made, for up to 10 addresses. It goes on a day of the week, or on a day of the month up to the 28th, which every month has. The form starts
at the 4th, when Google's figures for the month before are in. Days are in UTC, and the time of day is the install's to spread. Only live reports can be sent: fixed figures say the same each time.

**Each person gets their own**, so nobody sees who else does.

**Anyone can stop theirs.** Each email ends with a link to a page with one button. Opening the page does nothing by itself, as mail programs open links to check them.
What proves it is signed, and comes after the `#`, so it is in no server's log. An address taken off that way can't be put back on that link by the people here. So the list is kept for as long as the link is, even with the emails turned off.

**Sent once.** The next day is written down before anything is sent. If something goes wrong half way, an email is missed and never doubled. What went wrong is shown beside the link, and the
next one goes on its day. Days missed while the server was off are not caught up one by one: one email goes when it is back.

**It needs mail settings and the install's own address** (`DJANGO_CSRF_TRUSTED_ORIGINS`), as nobody's browser is there to say it. Without them the form says what is missing.

## Consequences

- The addresses are kept with the link and are in a workspace's export. Ending or deleting the link deletes them.
- There are no pictures and no figures in the email, and nothing says whether it was opened. The list of links says when a link was last opened.
- A changed `DJANGO_SECRET_KEY` breaks the stop links in emails already sent.
