"""Each page's target keyword. See docs/decisions/0111.

One a person chose comes first and is never changed for them. Then the keyword of the page's
brief. Then a suggestion, worked out from the page's own searches each time it is asked for, so
the same figures always give the same one. This picks among searches: it has no part in a brief's
terms or in a score."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import unquote, urlsplit
from uuid import UUID

from django.db import connection
from django.db.models import QuerySet

from briefs.models import Brief
from sites.models import PageKeyword, PageUrl, Site

from . import figures
from .models import Kind, SearchQuery, Source

Period = tuple[date, date]

# How many days a suggestion looks at, whatever dates are shown, so it doesn't change with them.
DAYS = 91
# How many of a page's searches are looked at, the most clicked first.
LOOKED_AT = 25
# A search that isn't in the title has to have shown the page this well.
CLICKS_LEAST = 3
IMPRESSIONS_LEAST = 10
POSITION_MOST = 20
# How much better another search has to do before it is suggested over a chosen one.
BETTER_TIMES = 2
BETTER_BY = 10

# Words that say nothing about what a page is on.
_SMALL = frozenset(
    ["a", "an", "and", "are", "at", "by", "for", "from", "how", "in", "is", "my", "of", "on", "or"]
    + ["the", "to", "what", "with", "you", "your"]
)
# Someone looking for a site, not for what is on it.
_OPERATORS = re.compile(r"""["{}]|\b(site|inurl|intitle|intext|filetype):""")


def has_operators(query: str) -> bool:
    return bool(_OPERATORS.search(query))


@dataclass(frozen=True)
class Searched:
    query: str
    clicks: int
    impressions: int
    position: float | None


@dataclass(frozen=True)
class Target:
    keyword: str = ""
    # `chosen`, `brief`, `suggested`, or empty with no keyword.
    source: str = ""
    # A search that does clearly better than the one a person chose.
    better: str = ""


def words(text: str) -> list[str]:
    """The words of a text that say something, in lower case."""
    return [w for w in re.findall(r"[^\W_]+", text.casefold()) if w not in _SMALL]


def spelled(keyword: str) -> str:
    """As Google spells a search, for telling whether two are the same."""
    return " ".join(keyword.casefold().split())


def chosen(workspace, site_id) -> dict[UUID, str]:
    rows = PageKeyword.objects.in_workspace(workspace).filter(site_id=site_id)
    return dict(rows.values_list("page_id", "keyword"))


def of_briefs(workspace, page_ids) -> dict[UUID, tuple[UUID, str]]:
    """The brief of each page, and its keyword. The one worked on last, when a page has several."""
    briefs = Brief.objects.in_workspace(workspace).filter(page_id__in=page_ids).order_by("updated", "id")
    return {page: (id_, keyword) for page, id_, keyword in briefs.values_list("page_id", "id", "keyword")}


def fixed(workspace, site_id, page: UUID) -> str:
    """One page's target keyword when a person or a brief gave it one, as in `targets`. Never a suggestion."""
    own = PageKeyword.objects.in_workspace(workspace).filter(site_id=site_id, page_id=page)
    said = own.values_list("keyword", flat=True).first()
    return said if said is not None else of_briefs(workspace, [page]).get(page, (None, ""))[1]


def recent(last: date) -> Period:
    return last - timedelta(days=DAYS - 1), last


def searches(workspace, site_id, period: Period) -> dict[UUID, list[Searched]]:
    """Each page's most clicked searches. Ranked by the database, as a site can have millions."""
    found = figures.kind_figures(workspace, site_id, Source.WEB, None, Kind.QUERY, [period])
    assert found is not None
    rows: QuerySet = found.rows
    names = ("address__key", "query_id", "clicks", "impressions", "position")
    sql, params = rows.order_by().values(*names).query.sql_with_params()
    urls, queries = PageUrl._meta.db_table, SearchQuery._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT page_id, query, clicks, impressions, position FROM ("
            " SELECT t.*, s.query, ROW_NUMBER() OVER (PARTITION BY t.page_id"
            '  ORDER BY t.clicks DESC, t.impressions DESC, s.query COLLATE "C") AS place'
            " FROM (SELECT u.page_id, q.query_id, SUM(q.clicks) AS clicks, SUM(q.impressions) AS impressions,"
            "  SUM(q.position * q.impressions) / NULLIF(SUM(q.impressions), 0) AS position"
            f"  FROM ({sql}) AS q(key, query_id, clicks, impressions, position)"
            f'  JOIN "{urls}" u ON u.key = q.key AND u.workspace_id = %s GROUP BY u.page_id, q.query_id) t'
            f' JOIN "{queries}" s ON s.id = t.query_id) ranked WHERE place <= %s ORDER BY page_id, place',
            [*params, getattr(workspace, "pk", workspace), LOOKED_AT],
        )
        by_page: dict[UUID, list[Searched]] = defaultdict(list)
        for page_id, text, clicks, impressions, position in cursor.fetchall():
            by_page[page_id].append(Searched(text, int(clicks), int(impressions), position))
    return dict(by_page)


@dataclass(frozen=True)
class Placed:
    """How a page did for its own keyword."""

    clicks: int
    impressions: int
    position: float


def placed(workspace, site_id, period: Period, wanted: dict[UUID, str]) -> dict[UUID, Placed]:
    """A page is left out when it never showed for it."""
    texts = {spelled(k) for k in wanted.values() if k}
    if not texts:
        return {}
    found = figures.kind_figures(workspace, site_id, Source.WEB, None, Kind.QUERY, [period])
    assert found is not None
    rows = found.rows.order_by().filter(query__query__in=texts, impressions__gt=0, position__isnull=False)
    page_of = dict(PageUrl.objects.in_workspace(workspace).values_list("key", "page_id"))
    sums: dict[UUID, list[float]] = {}
    for key, text, clicks, impressions, position in rows.values_list(
        "address__key", "query__query", "clicks", "impressions", "position"
    ).iterator():
        page_id = page_of.get(key)
        if page_id is not None and spelled(wanted.get(page_id, "")) == text:
            have = sums.setdefault(page_id, [0, 0, 0.0])
            have[0] += clicks
            have[1] += impressions
            have[2] += impressions * position
    return {
        page_id: Placed(int(clicks), int(shown), round(total / shown, 2))
        for page_id, (clicks, shown, total) in sums.items()
    }


def fits(query: str, title: str, address: str) -> bool:
    """Whether a search is what the page says it is about: all of it is in the title or the address,
    and it covers at least half of what the address names."""
    asked = set(words(query))
    path = set(words(unquote(urlsplit(address).path)))
    return (
        len(asked) > 1
        and asked <= path | set(words(title))
        and bool(path)
        and len(path & asked) * 2 >= len(path)
    )


def does_well(s: Searched) -> bool:
    enough = s.clicks >= CLICKS_LEAST or s.impressions >= IMPRESSIONS_LEAST
    return enough and s.position is not None and s.position <= POSITION_MOST


def suggested(
    pages: Iterable[tuple[UUID, str, str]], found: dict[UUID, list[Searched]], taken: Iterable[str]
) -> dict[UUID, str]:
    """A search for each page of (id, title, address), or none. A search goes to one page, the one it
    suits best, so a suggestion never sets two pages against each other. `taken` are spoken for."""
    ranked = []
    for page_id, title, address in pages:
        for s in found.get(page_id, ()):
            if _OPERATORS.search(s.query):
                continue
            fit = fits(s.query, title, address)
            if fit or does_well(s):
                # A click or two is chance, so below that the times it was shown say more.
                told = s.clicks if s.clicks >= CLICKS_LEAST else 0
                ranked.append((not fit, -told, -s.impressions, s.query, address, page_id))
    got: dict[UUID, str] = {}
    used = {spelled(k) for k in taken}
    for *_order, text, _address, page_id in sorted(ranked, key=lambda r: r[:-1]):
        if page_id not in got and spelled(text) not in used:
            got[page_id] = text
            used.add(spelled(text))
    return got


def better(keyword: str, found: list[Searched]) -> str:
    """A search that gets the page clearly more clicks than the keyword a person chose."""
    have = next((s.clicks for s in found if spelled(s.query) == spelled(keyword)), 0)
    for s in found:
        if s.clicks >= max(have * BETTER_TIMES, have + BETTER_BY) and not _OPERATORS.search(s.query):
            return "" if spelled(s.query) == spelled(keyword) else s.query
    return ""


def targets(
    workspace,
    site: Site,
    pages: list[tuple[UUID, str, str]],
    briefs: dict[UUID, str],
    last: date | None,
) -> dict[UUID, Target]:
    """The target keyword of each page of (id, title, address). `last` is the newest day of figures,
    or None for someone who may not see them, or without any."""
    own = chosen(workspace, site.pk)
    found = searches(workspace, site.pk, recent(last)) if last else {}
    fixed = {id_: own.get(id_) or briefs.get(id_, "") for id_, _title, _address in pages}
    ending = site.title_suffix
    bare = [(id_, t.removesuffix(ending) if ending else t, a) for id_, t, a in pages if not fixed[id_]]
    offered = suggested(bare, found, [k for k in fixed.values() if k])
    out = {}
    for id_, _title, _address in pages:
        if id_ in own:
            out[id_] = Target(own[id_], "chosen", better(own[id_], found.get(id_, [])))
        elif fixed[id_]:
            out[id_] = Target(fixed[id_], "brief")
        elif id_ in offered:
            out[id_] = Target(offered[id_], "suggested")
        else:
            out[id_] = Target()
    return out
