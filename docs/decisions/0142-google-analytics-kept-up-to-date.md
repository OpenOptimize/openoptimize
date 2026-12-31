# 0142: Google Analytics keeps itself up to date, and its history goes only by name

**Status:** accepted (2026-12-31). Refs #515. Builds on
[0141](0141-google-analytics-figures.md), and does as Search Console does in
[0082](0082-work-that-comes-round-again.md) and [0086](0086-search-console-history-is-only-deleted-on-purpose.md).

## Context

0141 imports a property when somebody asks. Google changes a day's figures for up to
12 days, and a site needs its new days without anyone pressing a button.

## Decision

**Every six hours, each property a site uses is read again.** The last three days are
read each time, as they change most. The other days that can still change are read once
a day. Days older than that are left alone (0141). If nothing ran for a while, the next
turn reads what was missed.

**On from the first import, with a switch for each property.** The switch is the
property's, so changing it on one site changes it on every site that uses it, and the
window says so. Turning it off ends an automatic import under way, never one a person
started. Pressing **Import** works either way and doesn't turn it back on.

**What keeps new figures out is said on the site's row**, with what to do: no keys, keys
refused, nothing connected, an account to reconnect, what Google said to the last
import, or no finished import for three days. A property whose switch is off only says
that an import failed.

**Revenue nobody connected may see is said apart**, in quieter words, as everything
else still comes in. An account that sees it fills it in at the next look (0141).

**Nothing deletes history but a person who types the property's name.** Taking a
property off a site, deleting the site or disconnecting Google keeps what was imported.
Settings → Sites lists it under **Kept Google Analytics history**. Deleting is refused
when it isn't what the person was shown. It runs a day at a time, so nothing waits
for it, and is tried again until nothing is left.

## Consequences

- A quiet property costs about 30 small requests at each look, and about 110 once a day.
- Google can't be asked again for what is deleted once the property itself is gone.
- A workspace export leaves out history that is being deleted.
