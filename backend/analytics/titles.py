"""Which words in a page's title say that a site has no such page. See docs/decisions/0146."""

from __future__ import annotations

from .models import AnalyticsProperty, NotFoundTitles, SiteAnalytics

# What a title says on most sites. "404" alone is also a car, a road and an area code.
TITLES = ("page not found", "404 not found", "error 404", "404 error", "404 page", "page can't be found")
TITLES_MAX = 20
TITLE_LEAST, TITLE_MOST = 3, 100


def titles_of(workspace, site_id) -> list[str]:
    own = NotFoundTitles.objects.in_workspace(workspace).filter(site_id=site_id).first()
    return own.titles if own else list(TITLES)


def titles_for(found: AnalyticsProperty) -> list[str]:
    """What to ask Google for: the words of every site that uses the property."""
    links = SiteAnalytics.objects.in_workspace(found.workspace_id).filter(property=found)
    said = {t.casefold() for link in links for t in titles_of(found.workspace_id, link.site_id)}
    return sorted(said)
