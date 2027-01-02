"""Which words in a page's title say that a site has no such page. See docs/decisions/0146."""

from __future__ import annotations

from collections.abc import Iterable

from .models import AnalyticsProperty, NotFoundTitles, SiteAnalytics

# What a title says on most sites. "404" alone is also a car, a road and an area code.
TITLES = ("page not found", "404 not found", "error 404", "404 error", "404 page", "page can't be found")
TITLES_MAX = 20
TITLE_LEAST, TITLE_MOST = 3, 100


def titles_of(workspace, site_id) -> list[str]:
    own = NotFoundTitles.objects.in_workspace(workspace).filter(site_id=site_id).first()
    return own.titles if own else list(TITLES)


def titles_for(found: AnalyticsProperty) -> list[str]:
    """What to ask Google for: the words of every site that uses the property, as they were typed. Google
    ignores capitals and nothing else, so another spelling of a letter would find no title."""
    links = SiteAnalytics.objects.in_workspace(found.workspace_id).filter(property=found)
    said = sorted(t for link in links for t in titles_of(found.workspace_id, link.site_id))
    return list({same(t): t for t in reversed(said)}.values())[::-1]


def same(title: str) -> str:
    """What two titles have in common when only their capitals differ."""
    return title.lower()


def lacks(found: AnalyticsProperty, titles: Iterable[str]) -> bool:
    """Whether Google has yet to be asked for some of these."""
    return not {same(t) for t in titles} <= {same(t) for t in found.not_found_titles}
