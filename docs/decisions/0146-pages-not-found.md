# 0146: A page counts as not found when its title says so

**Status:** accepted (2026-12-31). Refs #515. Builds on
[0141](0141-google-analytics-figures.md) and
[0145](0145-visits-from-ai-tools.md).

## Context

People follow links to pages a site doesn't have: old addresses, mistyped links, and
addresses an AI tool made up. Sending those people to a page that helps is quick work,
but the site has to know which addresses they are.

Google Analytics counts a view of a missing page like any other, and
[has no field](https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema)
for how the server answered. It does have `pageTitle`, and `pageReferrer` for the
address the person came from.

## Decision

**A view is of a missing page when the title has one of the site's phrases in it.** Every
site starts with six common ones, such as "page not found". They are matched anywhere in
the title, whatever the capitals. "404" alone isn't one of them, as it is also a car and
an area code. A site can have its own instead, up to 20.

**Google is asked only for those views**, as a kind of its own for each day, with a
[filter](https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/FilterExpression)
on the title. It is a handful of rows a day, not every page's title and referrer. New
phrases mean asking again for every day, so what was held is dropped and read again. A
property several sites use is asked for the phrases of all of them, and each site shows
only its own. Until the new phrases have been asked for, the list is unknown and never empty.

**Each address says where people came from.** What follows a `?` in a referrer is
dropped before it is stored, as it can name a person.

**"Likely made up by" an AI tool** is said when two things are true: a tool in the list
of 0145 led someone there, and the address was never one of the site's pages.

**The closest page is worked out from the words of the address.** Words in the last part
count twice. A word that a quarter of the site's addresses have counts for nothing. A
page is suggested when at least half of the words match, and ties are settled the same
way each time. It is a suggestion to check, so nothing is redirected from here. The
download has both addresses side by side, to start a list of redirects from.

## Consequences

- A missing page with an ordinary title isn't found, and a real page that has one of the
  phrases in its title is. The screen says how it decides.
- A server that sends people elsewhere from a missing page hides it from Google
  Analytics, and so from here.
- Someone who turned down tracking isn't counted, nor is a crawler. This isn't a list of
  every broken link.
- Google may refuse the title filter together with the referrer for some properties. The
  screen then says it won't give these. Only a real property can show whether that
  happens.
- On made-up figures for 1,000 missing addresses over two years, the list takes under a
  second. The closest pages of 5,000 take about as long again for one page of it.
