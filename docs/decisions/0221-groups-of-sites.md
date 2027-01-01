# 0221: Groups of sites, and one total that counts no page twice

**Status:** accepted (2026-12-31). Follows [0220](0220-all-sites-side-by-side.md) and [0118](0118-any-dates.md).

## Context

People look after sites for several clients or brands and want each one's total. Adding sites up is not safe by itself: one site can be a folder of
another, and two can cover some of the same pages.

## Decision

- **A group is a name and some sites.** A site can be in several. There are no groups in groups.
- **A group is private until it is shared.** A private one is seen by nobody else, owners and admins included. Anyone who can make briefs may share
  one, which everyone who sees the workspace's sites then sees. Its owner, workspace owners and admins can change or delete it. Only its owner can
  make it private again, as it would vanish for anyone else who did.
- **A site is counted whole or not at all.** Starting with the wider site, each is counted unless it covers a place that one already counted
  covers (`portfolio/overlap.py`). A place is an address and everything under it, less what the site leaves out. One site is wider than
  another when it has all of it and more, or has what is above a part they share: a whole website is wider than a site made of its blog and two other
  blogs. The screen names each site left out and
  the one it is part of. The part of a site that isn't shared is lost from the total. That is better than counting pages twice, and it is said.
- **Every figure of a total is of the same sites.** With dates to compare, only sites with every day of both take part, so one whose
  figures stopped is not a fall. Compared with nothing, a site with some of the days counts, and the total says it could be more.
- **Totals add up what each site's own row is worked out from.** CTR is all clicks over all impressions, and position is weighted by impressions, as
  within one site. Nothing is averaged across sites.
- **A group's dates come from its own sites,** by the rule of 0220. The same site can show a day more or less in a group than in All sites.
- **Hidden sites are listed in a group,** as they are in its total.
- **When a person is removed for good,** their private groups go, and their shared ones stay with no owner.

## Consequences

- Which site counts depends only on what the sites cover, and on which was added first when they cover the same. It never depends on their figures, so a
  total doesn't change its sites from one day to the next unless one has no figures.
- Groups are in a workspace's export, private ones included, as everything of the workspace is.
