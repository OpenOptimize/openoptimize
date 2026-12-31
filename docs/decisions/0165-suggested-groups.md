# 0165: Suggested groups

**Status:** accepted (2026-12-31). Builds on [0164](0164-page-and-keyword-groups.md). Refs #437.

## Context

A new site has no groups, and thinking up the first ones is the hard part. The site already says what its parts are: its folders, and the words its
searches share.

## Decision

- **A suggestion is only a rule.** Choosing one opens a new group with the rule filled in and everything it finds shown. Nothing is a group until it is saved.
- **Page groups come from folders** with five pages or more and no more than 80% of the site's pages, because a folder with nearly all of them isn't a part of
  the site. A folder whose pages are all in one folder inside it gives way to that one. They are in order of clicks over the newest 28 days, then pages,
  then address.
- **Keyword groups come from words that searches share when those searches also share pages.** Of the newest 28 days, the 2,000 searches with the most clicks
  are looked at. A word of four letters or more, or two words beside each other, is suggested when:
  - it is in at least five of them and no more than half, because a word in most of them is what the whole site is about
  - at least half of its searches lead mostly to a page that another of its searches leads to.
- They are in order of clicks, then number of searches, then the longer, then the alphabet. One that shares more than half its searches with one before it is left out.
- **Words that say little are left out** by a fixed list of common English words. Words such as "price" and "hire" need another word beside them. In other
  languages nothing is on the list, so a common word can be suggested, and the most a word can be in still keeps out the worst.
- Searches with a brand word are left out once the site has brand words, because **Branded** is a filter already.
- **At most twelve of a kind.** One that has a rule or a name of a group the site already has isn't suggested.
- The number beside each is what its rule finds in everything held, the same as the preview shows, and not only in what was looked at.
- This isn't the scorer's matching of terms, and none of it touches a score. Words are compared as they are written, and "gutter" and "gutters" are two.
- With 1.7 million rows and 100,000 searches it took about 4 seconds on a busy machine. It is only asked for when someone opens suggestions, or has no groups.
