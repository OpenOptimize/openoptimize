# 0117: Search Console answers are never quietly wrong, and empty days are not asked for

**Status:** accepted (2026-12-29). Refs #479. Builds on
[0081](0081-everything-search-console-has.md) and
[0094](0094-search-console-figures-are-queried-freely.md).

## Context

A full import of real figures, and questions asked of it, showed four things:

- A misspelled field was left out without a word, so `filter` for `filters` gave the total of everything.
- More than half of an import's requests were for splits of days that Google had already listed with no clicks
  and no impressions.
- A period from before the first day held came back as 0, or too low, and not `partial`.
- Google refuses some splits, such as generative AI by query. Asking for one gave 0 and missing days.

## Decision

- **A field that isn't known is refused, by name**, nested ones too, in the Search Console query of the
  public API and in every Search Console tool of the MCP server. Other addresses and tools stay as they
  were.
- **A day listed with no clicks and no impressions is held without asking.** Each kind of it is
  stored as held with no rows, just as if Google had been asked, so nothing that reads it can tell. No
  split can have what the total hasn't: two pages in one result are one impression of the property, so
  pages can only add up to more than a total that isn't 0. It is still asked for:
  - while it is under five days old, as Google can add to it;
  - within three days of the oldest Google keeps, where it answers with part of a day;
  - when the total stored for it isn't 0, as Google can answer with nothing for a moment;
  - for hours, which come from another set of Google's;
  - for web search's own pages and searches, which are read apart and first;
  - until Google has given one day of that kind, so that a kind it refuses is still found out and never
    looks held.
- **Days never imported make an answer `partial`**, its `whole` too, in either period of a comparison. Those
  are days nobody has figures for and no import is known to have asked about: before the furthest an import
  has looked, after the last one, or before Google had that kind of figures. Any other day that isn't listed was
  quiet, as 0094 says. With several properties, one that looked stands for another whose pages it all has.
- **A gap between two imports counts too**, when none is known to have covered it. Each import asks about
  every source and goes back a month at least, or as far as the oldest day it brought of any source, so that
  much is taken as asked. An import that finishes notes from when every day has been looked at with no gap
  (`unbroken_since`), carrying on from the one before where the two meet. For imports from before that was
  noted, this can call quiet days unknown once too often.
- **The newest days don't make an answer partial** for five days, while Google may not have finished them.
  The notes give the newest final day.
- **A split Google refused and never gave is refused in turn**, with the splits there are. It goes by what
  Google said when it was imported and not by a fixed list. Imports go on asking now and then, as 0081 has it, so
  if Google starts to give one it is there. No answer in the meantime doesn't take the refusal back.
  Until it has been asked for, the days are missing.

## Consequences

- `days.missing` still lists only days there are figures for. Days never imported are counted in `notes`: a
  period can have thousands.
- Asking for 28 days after importing one month can be partial by a day or two, as the newest final day is
  some days back.
- An import that runs every day still asks for each empty day once, while it is new.
