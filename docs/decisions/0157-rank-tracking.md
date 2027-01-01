# 0157: Rank tracking follows chosen searches in Search Console's own figures

**Status:** accepted (2026-12-31). Builds on [0111](0111-target-keywords.md) and
[0150](0150-reports-are-registered-and-share-one-screen.md).

## Context

People want to pick the searches that matter and see where they come for them, day by day. Tools that search Google to find out charge for each search and
know nothing from before they were set up. Search Console already gives the average position of every search a site was seen for, for up to 16 months.

## Decision

- **Positions are read from the stored figures.** Nothing is asked of Google or of a search data service. The report says plainly that a position is the
  average where the site appeared, and not a live check.
- **A search is followed for one page, or for the whole site.** For a page, it goes by Google's figures by page, with all of the page's addresses together.
  For the whole site, it goes by the property's own when there are any for every day stored, and by page when there aren't. That is decided once, over
  everything stored, so that the table and the chart of each day agree.
- **Target keywords are followed by default**, each for its own page: those a person chose, and those of briefs. They aren't copied into a list, so a new
  one is followed at once and an old one no longer is. Those only suggested are a setting, as they can change with each day's figures, and a list that
  changes by itself can't be tracked. With nothing else to follow, the report offers them.
- **Only what a person decides is stored**: another search to follow, or a target keyword to stop following (`reports.FollowedSearch`).
  Stopping a page's search that nobody chose as its target keyword only counts against suggestions: it isn't followed if it is suggested later, and is if someone chooses it.
  So nothing has to work out the site's suggestions when someone selects **Stop following**. Following a stopped target keyword again only undoes the
  stop. One followed for a page that left the site stays until someone stops it, and for a page that now leads to another it goes to that one, even when the
  same search was stopped there.
- **A day has a position, wasn't seen, or hasn't come in.** They are told apart, and neither of the last two is ever drawn as 0. Google leaves out rare
  searches, so one that wasn't seen may have been shown a few times. The report says so. With more than a quarter of the days missing, one without a position
  is said to be unknown, not unseen. So is one for a page that no property covers.
- **The best and worst day are given with how often it was shown on them**, as an average of one impression says little.
- **Up or down means by at least one place** against as many days before. It isn't said when more than a quarter of either is missing.

None of this chooses a brief's terms or changes a score.

## Consequences

A search the site isn't seen for has no position, where a live check might say 60 or 90. The newest two or three days are never here, because Google is
still counting them. There is no limit on how many searches are followed, as each costs nothing.
