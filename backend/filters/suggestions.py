"""Groups a site might want, by fixed rules. See docs/decisions/0165.

Each is only a rule to look at. Nothing is a group until someone saves it."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import unquote
from uuid import UUID

from django.db.models import QuerySet, Sum

from googledata import performance, query, sitepages
from googledata.models import SearchQuery
from googledata.properties import of_site
from sites.models import SitePage

from . import tree
from .groups import PAGE, QUERY, Places
from .models import BrandWords, SiteGroup
from .sql import Compiler
from .words import SMALL, WANTING

MOST = 12
PAGES_LEAST = 5
SEARCHES_LEAST = 5
# More of the site than this isn't a part of it.
WHOLE = 0.8
# The searches with the most clicks. The rest are many and say little.
LOOKED_AT = 2000
# A word in more of the searches than this is what the whole site is about.
EVERYWHERE = 0.5
# Of a word's searches, those that must lead to a page another of them leads to.
TOGETHER = 0.5
# Of the smaller of two, what they can share before they are the same thing twice.
OVERLAP = 0.5
SHORTEST = 4
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


@dataclass(frozen=True)
class Suggestion:
    name: str
    rules: list[dict]
    # What the rule finds now.
    count: int
    examples: list[str]


def of_pages(workspace: Any, site_id: UUID, period: sitepages.Period | None) -> list[Suggestion]:
    """The site's folders."""
    places = Places(workspace, site_id)
    own = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page__excluded=False)
    ids = [id_ for id_ in own.values_list("page_id", flat=True) if id_ in places.pages]
    several = len({places.pages[id_].key.split("/", 1)[0] for id_ in ids}) > 1
    found: dict[str, set[UUID]] = defaultdict(set)
    for id_ in ids:
        for folder in _folders(places.pages[id_].key, several):
            found[folder].add(id_)
    fits = {f: p for f, p in found.items() if PAGES_LEAST <= len(p) <= WHOLE * len(ids)}
    clicks: dict[UUID, int] = {}
    if period:
        said = sitepages.figures_by_page(workspace, site_id, [period])
        clicks = {id_: figures["clicks"] for id_, figures in said.items()}
    # A folder whose pages are all in one folder of its own says the same as that one.
    inside = {f for f in fits for g in fits if g != f and g.startswith(f) and fits[g] == fits[f]}
    ranked = sorted(
        fits.keys() - inside, key=lambda f: (-sum(clicks.get(i, 0) for i in fits[f]), -len(fits[f]), f)
    )
    out = []
    taken = _taken(workspace, site_id, PAGE)
    for folder in ranked:
        rules = [{"on": "address", "operator": "starts_with", "value": folder}]
        name = _named(folder)
        if _have(rules, taken):
            continue
        if name.casefold() in taken.names:
            name = folder
        if name.casefold() in taken.names:
            continue
        taken.names.add(name.casefold())
        best = sorted(fits[folder], key=lambda i: (-clicks.get(i, 0), places.pages[i].address))
        examples = [places.pages[i].address for i in best[:3]]
        out.append(Suggestion(name, rules, len(fits[folder]), examples))
        if len(out) == MOST:
            break
    return out


def _folders(key: str, several: bool) -> Iterable[str]:
    host, _, path = key.partition("/")
    parts = path.split("?", 1)[0].split("/")[:-1]
    for n in range(1, len(parts) + 1):
        if parts[n - 1]:
            yield f"{host if several else ''}/{'/'.join(parts[:n])}/"


def _named(folder: str) -> str:
    last = re.sub(r"[-_+\s]+", " ", unquote(folder.rstrip("/").rsplit("/", 1)[-1])).strip()
    return (last[:1].upper() + last[1:])[:80] or folder[:80]


def of_searches(workspace: Any, site_id: UUID, asked: performance.Asked) -> list[Suggestion]:
    """Words shared by searches that lead to the same pages."""
    asked = replace(asked, periods=asked.periods[:1])
    compiler = Compiler(workspace, site_id)
    rows = BrandWords.objects.in_workspace(workspace).filter(site_id=site_id)
    if any(row.words for row in rows):
        # A brand is a group already: "Branded" is a filter of its own.
        plain = tree.from_json([{"on": "branded", "operator": "is", "value": "no"}], tree.RULES[QUERY])
        asked = replace(asked, narrow=compiler.counted(plain))
    clicks, page_of = _searched(query.rows_of(workspace, site_id, asked.question(by=["query", "page"])))
    having: dict[str, set[str]] = defaultdict(set)
    for text in clicks:
        for phrase in _phrases(text):
            having[phrase].add(text)
    fits = {
        phrase: texts
        for phrase, texts in having.items()
        if SEARCHES_LEAST <= len(texts) <= EVERYWHERE * len(clicks) and _together(texts, page_of)
    }
    # Two words say more than one that finds as much.
    ranked = sorted(fits, key=lambda p: (-sum(clicks[t] for t in fits[p]), -len(fits[p]), -len(p), p))
    out: list[Suggestion] = []
    kept: list[set[str]] = []
    taken = _taken(workspace, site_id, QUERY)
    named = SearchQuery.objects.in_workspace(workspace).filter(property__in=of_site(workspace, site_id))
    for phrase in ranked:
        rules = [{"on": "query", "operator": "contains", "value": phrase}]
        if any(len(fits[phrase] & other) > OVERLAP * min(len(fits[phrase]), len(other)) for other in kept):
            continue
        if _have(rules, taken) or phrase.casefold() in taken.names:
            # Those much like it are had too.
            kept.append(fits[phrase])
            continue
        kept.append(fits[phrase])
        name = (phrase[:1].upper() + phrase[1:])[:80]
        found = compiler.in_group(SiteGroup(kind=QUERY, rules=rules))
        examples = sorted(fits[phrase], key=lambda t: (-clicks[t], t))[:3]
        count = named.filter(found).values("query").distinct().count()
        out.append(Suggestion(name, rules, count, examples))
        if len(out) == MOST:
            break
    return out


def _searched(rows: QuerySet) -> tuple[dict[str, int], dict[str, str]]:
    """The searches with the most clicks, and the address each got the most from."""
    rows = rows.order_by()
    first = ("-clicked", "-shown")
    by_query = rows.values("query__query").annotate(clicked=Sum("clicks"), shown=Sum("impressions"))
    top = by_query.order_by(*first, "query__query").values_list("query__query", "clicked")
    clicks = dict(top[:LOOKED_AT])
    by_both = rows.filter(query__query__in=list(clicks)).values("query__query", "address__key")
    pages = by_both.annotate(clicked=Sum("clicks"), shown=Sum("impressions"))
    best: dict[str, str] = {}
    for text, key in pages.order_by(*first, "address__key").values_list("query__query", "address__key"):
        best.setdefault(text, key)
    return clicks, best


def _phrases(text: str) -> set[str]:
    """Its words and each two beside each other, as they stand in it, so that "contains" finds them."""
    text = text.lower()
    found = [(m.group(), m.start(), m.end()) for m in _WORD.finditer(text)]
    alone = {word for word, *_ in found if len(word) >= SHORTEST and not word.isdigit()}
    out = alone - SMALL - WANTING
    for (one, start, _), (two, _, end) in zip(found, found[1:], strict=False):
        if not SMALL & {one, two} and not {one, two} <= WANTING and len(one) + len(two) >= SHORTEST:
            out.add(text[start:end])
    return out


def _together(texts: set[str], page_of: dict[str, str]) -> bool:
    pages = Counter(page_of[text] for text in texts if text in page_of)
    return sum(n for n in pages.values() if n > 1) >= TOGETHER * len(texts)


@dataclass
class _Taken:
    names: set[str]
    values: set[tuple[str, str]]


def _taken(workspace: Any, site_id: UUID, kind: str) -> _Taken:
    rows = SiteGroup.objects.in_workspace(workspace).filter(site_id=site_id, kind=kind)
    names, values = set(), set()
    for name, rules in rows.values_list("name", "rules"):
        names.add(name.casefold())
        for part in tree.parts(tree.from_json(rules, tree.RULES[kind])):
            values |= {(part.on, value.casefold()) for value in part.values}
    return _Taken(names, values)


def _have(rules: list[dict], taken: _Taken) -> bool:
    return (rules[0]["on"], rules[0]["value"].casefold()) in taken.values
