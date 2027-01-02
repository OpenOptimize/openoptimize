"""The addresses people land on that the site has no page at: which, how often, where they came from,
and which page they may have wanted. See docs/decisions/0146.

Google Analytics doesn't say how a page answered. What it has is the title, so a page counts as not
found when its title says so. Which words say so is up to the site.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from uuid import UUID

from django.db.models import Q, QuerySet, Sum

from googledata.sitepages import Period
from sites.models import Page, PageUrl, SitePage

from . import ai_tools, figures, visits
from .models import AnalyticsPart, Kind, NotFoundDay
from .properties import of_site
from .titles import lacks, titles_of

# How alike two addresses have to be, from 0 to 1, for one to be suggested for the other.
ALIKE = 0.5
# A word in this share of the addresses, and in at least so many, tells no page from another.
COMMON, COMMON_LEAST = 0.25, 10
FROM_SHOWN = 5


def _titled(titles: Iterable[str]) -> Q:
    where = Q(pk__in=[])
    for title in titles:
        where |= Q(title__icontains=title)
    return where


def _days(workspace, site_id, period: Period) -> QuerySet:
    rows = figures.site_days(NotFoundDay, workspace, site_id, period)
    return rows.filter(_titled(titles_of(workspace, site_id)))


def _stale(workspace, site_id) -> bool:
    """Whether what is held came in for other words. It says nothing of who saw these."""
    wanted = titles_of(workspace, site_id)
    older = [p.id for p in of_site(workspace, site_id) if lacks(p, wanted)]
    parts = AnalyticsPart.objects.in_workspace(workspace).filter(property__in=older, kind=Kind.NOT_FOUND)
    return parts.exists()


def table(workspace, site_id, periods: list[Period], search: str = "", show: str = "") -> dict:
    """Every such address with a view on these dates, the most viewed first."""
    covers = [visits.coverage(workspace, site_id, Kind.NOT_FOUND, [period]) for period in periods]
    if _stale(workspace, site_id):
        return {"rows": [], "views": 0, "absent": True, "missing": 0, "compared": False, "partial": False}
    # A page that a day still missing would have had looks new.
    compared = visits.whole(covers)
    views: dict[str, list[int]] = defaultdict(lambda: [0 for _ in periods])
    titles: dict[str, Counter] = defaultdict(Counter)
    came: dict[str, Counter] = defaultdict(Counter)
    for n, period in enumerate(periods):
        rows = _days(workspace, site_id, period).order_by()
        for key, title, source, count in rows.values_list("place__key", "title", "came").annotate(
            n=Sum("views")
        ):
            views[key][n] += count
            if n == 0:
                titles[key][title] += count
                came[key][source] += count
    known = _known(workspace, list(views))
    rows = []
    for key, counts in views.items():
        if not counts[0]:
            continue
        tools = Counter()
        for source, count in came[key].items():
            if tool := ai_tools.tool_of(source.split("/")[0], ""):
                tools[tool] += count
        rows.append(
            {
                "name": key,
                "title": _most(titles[key]),
                "views": counts[0],
                "before": counts[1] if compared else None,
                "came": [{"source": s, "views": v} for s, v in _in_order(came[key])[:FROM_SHOWN]],
                "more": max(0, len(came[key]) - FROM_SHOWN),
                "ai": [{"source": s, "views": v} for s, v in _in_order(tools)],
                # Never seen on the site, and an AI tool led someone there.
                "made_up": bool(tools) and key not in known,
                "was_page": key in known,
            }
        )
    words = search.casefold().split()
    rows = [r for r in rows if all(w in f"{r['name']} {r['title']}".casefold() for w in words)]
    if show:
        rows = [r for r in rows if r["ai" if show == "ai" else "was_page"]]
    rows.sort(key=lambda r: (-r["views"], r["name"]))
    return {
        "rows": rows,
        "views": sum(r["views"] for r in rows),
        "absent": not covers[0]["held"],
        "missing": len(covers[0]["missing"]),
        "compared": compared,
        # Google estimated some of it, or left small numbers out.
        "partial": any(covers[0][flag] for flag in ("sampled", "held_back", "rolled_up")),
    }


def _in_order(counts: Counter) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda one: (-one[1], one[0]))


def _most(counts: Counter) -> str:
    return _in_order(counts)[0][0]


def _known(workspace, keys: list[str]) -> set[str]:
    """The addresses a page has been known by."""
    urls = PageUrl.objects.in_workspace(workspace).filter(key__in=keys)
    return set(urls.values_list("key", flat=True))


# --- what they may have wanted ------------------------------------------------------------


def _words(path: str) -> dict[str, int]:
    """The words of an address and what each counts for: those of its last part twice as much."""
    parts = [re.findall(r"[^\W_]+", part.casefold()) for part in path.strip("/").split("/")]
    found = {word: 1 for part in parts[:-1] for word in part}
    return {**found, **dict.fromkeys(parts[-1], 2)}


def nearest(workspace, site_id, keys: list[str]) -> dict[str, UUID]:
    """The site's own page whose address has most words in common with each of these. The same one
    each time: ties go to the shorter address, then to the first by letter."""
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id)
    pages = Page.objects.in_workspace(workspace).filter(id__in=listed.values("page_id"), excluded=False)
    # One that didn't answer the last time it was read is no use to anyone.
    pages = pages.filter(Q(status_code=None) | Q(status_code__lt=400))
    urls = PageUrl.objects.in_workspace(workspace).filter(
        kind=PageUrl.Kind.CURRENT, page__in=pages.values("id")
    )
    every = [
        (key, _words(path), page_id) for key, path, page_id in urls.values_list("key", "path", "page_id")
    ]
    seen = Counter(word for _key, words, _id in every for word in words)
    common = {word for word, n in seen.items() if n >= max(COMMON_LEAST, COMMON * len(every))}

    def telling(words: dict[str, int]) -> dict[str, int]:
        return {word: counts for word, counts in words.items() if word not in common}

    wanted = {key: telling(_words(key.partition("/")[2])) for key in keys}
    asked = {word for words in wanted.values() for word in words}
    having: dict[str, list[tuple[str, UUID, int, int]]] = defaultdict(list)
    for key, words, page_id in every:
        words = telling(words)
        whole = sum(words.values())
        for word in words.keys() & asked:
            having[word].append((key, page_id, words[word], whole))
    found: dict[str, UUID] = {}
    for key, words in wanted.items():
        shared: dict[tuple[str, UUID, int], int] = defaultdict(int)
        for word, counts in words.items():
            for other, page_id, theirs, whole in having.get(word, ()):
                if other != key:
                    shared[other, page_id, whole] += counts + theirs
        own = sum(words.values())
        scored = [(n / (own + whole), other, page_id) for (other, page_id, whole), n in shared.items()]
        scored = [one for one in scored if one[0] >= ALIKE]
        if scored:
            best = min(scored, key=lambda one: (-one[0], len(one[1]), one[1]))
            found[key] = best[2]
    return found
