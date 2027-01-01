# 0162: Branded searches, by a site's own words and by Google

**Status:** accepted (2026-12-31). Builds on [0093](0093-every-split-search-console-gives.md) and
[0160](0160-filters-every-site-screen-shares.md). Refs #437.

## Context

People who search for a name already know it. Their clicks say little about how well pages rank, so they are looked at apart from
the rest. Google tells the two apart since 21 February 2026, but only for whole properties with enough searches. Nobody can see or
change what it decides ([Google's API reference](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)).

## Decision

- **Both are shown, side by side and never mixed**, on Search Console under Branded. Each says what it is.

  | | By your brand words | By Google |
  |---|---|---|
  | Who decides | People, with a list for each site | Google |
  | Days | Every day held | From 21 February 2026 |
  | Searches Google hides | On neither side, as their own row | Counted on one side or the other |
  | Can be changed | Yes, for every day at once | No |
  | Can filter other screens | Yes | No |

- **The site's own list starts empty.** Its name and address are suggested, and nothing is branded until someone saves them. A guess
  that nobody checked would be read as a fact.
- **A search is branded when it has a brand word in it, as a word of its own.** A word of five letters or more also counts with one letter
  wrong, missing, added or swapped with the next. The first letter must be right. Shorter words must be exact: one
  letter turns too many of them into another word. So must every word of a name with more than three: with many words, each off by a letter, one odd search
  could keep the pattern busy for minutes.
- **The words of a longer name can be joined** by nothing, a space or a sign, so "Example Flights" also finds "exampleflights" and
  "example-flights".
- **Some searches can be kept out**, with a second list. It is read exactly as written, for a brand that is also an everyday word.
- **"Northwind" and "North Wind" are two lines.** The second finds both spellings, and the first only one.
- **What a list finds is shown before it is saved**, most clicks first, with the misspelled ones marked.
- **It is worked out when asked for, in Python.** Nothing is stored for each search, so new searches and a changed list count at
  once. For 100,000 searches it took 0.06 seconds with one brand word and 0.2 with twenty. The same patterns in Postgres took about three seconds for each word.
- **The filter is a condition on queries** like any other, so it follows 0160: on Search Console it changes the chart and every list, and on Pages
  it finds pages that were shown for a branded search.

## Consequences

- Words in scripts written without spaces are found anywhere in a search, because there is no edge to look for.
- Accents matter: "cafe" is one letter away from "café", so it is found in names of five letters or more and not in shorter ones.
- Days without an answer in either period take the comparison away, because fewer days would look like a rise or a fall.
- Shares are of everything only where the total is counted the same way and no day is missing. Otherwise the screen says they
  are of the searches told apart.
- Google's own split hasn't been seen with a real property here. Tests use made-up answers in the shape of its documentation.
