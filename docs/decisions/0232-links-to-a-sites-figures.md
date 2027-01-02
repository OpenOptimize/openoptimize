# 0232: A link can show some of a site's figures

**Status:** accepted (2026-12-31). Refs #80. Builds on [0031](0031-shared-link-hardening.md), [0042](0042-share-link-tokens-sealed-at-rest.md) and
[0113](0113-the-search-console-screen.md).

## Context

A brief could be shared with a link. A site's figures couldn't, so people sent screenshots, or gave a client an account that showed everything.

## Decision

**What it shows is chosen when it is made**, and kept with the link: which screens, which figures, the dates and comparison, the kind of search, country,
device, and up to ten filters by query or URL. The server applies all of it. A visitor can page, sort and search what is there. They choose other dates only
if the link lets them, and then any dates. They can't widen anything else.

**Everything not chosen stays on the server.**

- Each answer has its own shape, written out field by field, and is built with it. A field that isn't in the shape is never sent, so a figure added to the app
  later doesn't appear on old links by itself.
- A figure that isn't chosen is not sent, and can't order the rows either: the order would give it away.
- Every row leads to the public page it is of, and never to a screen here. There are no ids, target keywords, scores, briefs, costs or names in any answer. A page's own
  title is shown, as it is public.
- Why Google's figures can't be read is for the people here. A visitor is told to try later.
- The link's own name, such as "For Kim", is never sent.
- A link to dates with no figures says so. It never shows other dates in their place, unless visitors can choose dates: then it opens on the dates there are, and says which.
- The screen's richer filters (decision 0160) can't go in a link yet. The form names each one it leaves out, because it could be there to keep something out of sight. Filters joined by "or" are all left out, never treated as if every one had to hold.
- The text of a "without" filter isn't sent. What was left out is often a name to keep quiet, so the page says only that some queries or URLs are left out.
- A filter by URL compares what a person reads: codes such as `%20` are read however many times they were coded, letters that look the same are one, `+` is a space, and capitals and the ways to write an accent are one. An address has many spellings, and one left out must not get through by another. When in doubt, a "without" filter leaves out more: spaces in a row count as one, and text found in the raw address counts too. A "with" filter goes only by what is read, so `20` isn't in `%20`.
- The newest days, which Google may still change, are left out of a link with a filter, as Google gives them only for the whole site, and of a link to fixed dates.

**Only owners and admins make one.** They are the ones who see Search Console's figures, and a link hands those on.

**A password is optional.** It is hashed as an account's is. Before it is given, the answer says only that there is one. After it, the browser keeps a signed cookie
for that link alone, for 7 days, which stops counting when the password changes. Ten wrong tries in 15 minutes from one address, and 100 from everyone, are counted before
the password is checked. A right one is given back, so an office can open one link together. Requests without the password have their own limit, so they
can't use up that of those who have it. Someone could use up the 100 to keep others out for 15 minutes. That is better than letting them guess.

**It can end on a date, and be ended at once.** A link that has ended, has run out or never existed answers the same. One that ran out can be given a new date. One that was ended can't be
brought back.

**The same limits as links to briefs**, and 90 requests a minute for the figures, which cost more to work out. Tokens are sealed in the database and
hidden in the logs in the same way. `end_links` ends these too. Answers are never cached, and pages behind a link ask search engines to stay out.

**A link belongs to the workspace, not to who made it.** It works on when they leave or lose their role, as links to briefs do. The list says who made each, so
it can be ended.

**Both kinds are in one list**, with who made each and when it was last opened. Links to sites are listed for owners and admins only.

**What can be shared is a list** in `backend/sharing/screens.py`. A new screen is one line there, a function that answers it, and a component in
`frontend/src/components/view/` if none of those there fits. The tests walk every screen in the list for what must never be in an answer.

## Consequences

- A link stored in a way this version can't read opens nothing. It is still listed, and can be ended.
- Deleting a site deletes its links. A workspace's export lists them without their addresses or passwords.
- Someone with a link that lets them choose dates can read back as far as the figures go.
- A filter by query leaves rare searches out, as Google does, so its totals are too low. The page says so.
- A link shows the figures as they are when it is opened. A report whose figures stay as they were is a separate thing.
