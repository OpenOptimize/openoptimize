"""Searches Google shows the site for that none of its pages is about. See docs/decisions/0115.

Only the days Google has finished with count, and the same figures always give the same list."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit
from uuid import UUID

from briefs.models import Brief

from . import keywords, performance, query
from .models import Source
from .sitepages import Period, Row

# Further down than this, so no page is close to being found for it.
BELOW = 20
SHOWN_LEAST = 10
# The longest keyword a brief takes.
LONGEST = 120


@dataclass
class Idea:
    keyword: str
    impressions: int
    position: float
    # The site's brief for it, the one worked on last.
    brief: UUID | None = None


def found(workspace, site_id, period: Period, rows: list[Row], ending: str = "") -> list[Idea]:
    """Those worth a page of their own, the most shown first. `rows` are the site's pages, and
    `ending` is what all their titles end in."""
    question = query.Question(
        source=Source.WEB,
        start=period[0],
        end=period[1],
        by=["query"],
        limits=[
            query.Limit("position", at_least=BELOW),
            query.Limit("impressions", at_least=SHOWN_LEAST),
        ],
        sort="impressions",
        limit=performance.EVERY,
    )
    merged: dict[str, Idea] = {}
    for row in query.ask(workspace, site_id, question)["rows"]:
        text, shown, place = keywords.spelled(row["query"]), row["impressions"], row["position"]
        if place <= BELOW or len(text) > LONGEST or keywords.has_operators(text):
            continue
        have = merged.get(text)
        if have is None:
            merged[text] = Idea(text, shown, place)
        else:
            total = have.impressions + shown
            have.position = round((have.position * have.impressions + place * shown) / total, 2)
            have.impressions = total
    about = _About(rows, ending)
    kept = [idea for idea in merged.values() if not about.covers(idea.keyword)]
    briefs = _briefs(workspace, site_id)
    for idea in kept:
        idea.brief = briefs.get(idea.keyword)
    return sorted(kept, key=lambda i: (-i.impressions, i.keyword))


class _About:
    """What the site's pages are about, for telling whether one of them covers a search."""

    def __init__(self, rows: Iterable[Row], ending: str) -> None:
        # Each word, and the pages that have it, as a site can have thousands of each.
        self.pages: dict[str, set[int]] = defaultdict(set)
        self.targets = set()
        for n, row in enumerate(rows):
            title = row.title.removesuffix(ending) if ending else row.title
            path = unquote(urlsplit(row.address).path)
            for word in keywords.words(f"{title} {path} {row.target.keyword}"):
                self.pages[word].add(n)
            if row.target.keyword:
                self.targets.add(keywords.spelled(row.target.keyword))

    def covers(self, text: str) -> bool:
        """Also true of a search that says too little to write a page for."""
        asked = set(keywords.words(text))
        if len(asked) < 2 or text in self.targets:
            return True
        return bool(set.intersection(*(self.pages.get(word, set()) for word in asked)))


def _briefs(workspace, site_id) -> dict[str, UUID]:
    own = Brief.objects.in_workspace(workspace).filter(site_id=site_id).order_by("updated", "id")
    return {keywords.spelled(keyword): id_ for id_, keyword in own.values_list("id", "keyword")}
