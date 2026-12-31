"""Addresses crawlers asked for that the site never had, as far as anything here shows, and the page
each was most likely meant to be. See docs/decisions/0190.

The closest page is found by a fixed rule about the words in an address. It has nothing to do with
how a draft is scored.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from itertools import combinations
from urllib.parse import unquote
from uuid import UUID

from django.db.models import Exists, OuterRef, Q, QuerySet

from sites.models import PageUrl

from .figures import _own_pages
from .models import CrawlerLog, CrawlerPageDay

NOT_THERE = (404, 410)
# How much of the two last parts has to be the same words, from 0 to 1.
CLOSE = 0.5
# Words that say nothing of what a page is about.
SMALL = frozenset(
    ("a", "an", "and", "are", "as", "at", "by", "for", "from", "how", "in", "is", "it")
    + ("of", "on", "or", "that", "the", "this", "to", "what", "with", "your")
)
ENDINGS = re.compile(r"\.(html?|php|aspx?|jsp)$")
YEAR = re.compile(r"(19|20)\d\d")
NUMBER = re.compile(r"\d+")
# Something in more of a site's addresses than this doesn't tell its pages apart. It also keeps one look
# short on a site where every address has the same word.
COMMON = 100


# Given the page, whole or told it has what it had before.
GIVEN = Q(status__range=(200, 299)) | Q(status=304)


def never_there(log: CrawlerLog, rows: QuerySet, *, worked: Q | None = None) -> QuerySet:
    """Of these totals by address, those for one that was only ever not there: no crawler was given
    it or sent on from it, at any time and whoever it was, and no page of the site is known by it. With
    `worked`, only answers like that show it was there."""
    there = CrawlerPageDay.objects.in_workspace(log.workspace_id).filter(worked or Q(status__lt=400), log=log)
    known = PageUrl.objects.in_workspace(log.workspace_id).filter(page__in=_own_pages(log).values("id"))
    # Not `NOT IN`: once what is in it outgrows Postgres's memory for it, it is read again for every row.
    rows = rows.filter(
        ~Exists(there.filter(address_id=OuterRef("address_id"))),
        ~Exists(known.filter(key=OuterRef("spelled"))),
        status__in=NOT_THERE,
    )
    return rows.exclude(address_id__in=_spelled_otherwise(rows, known))


def _spelled_otherwise(rows: QuerySet, known: QuerySet) -> list[int]:
    """Those that are a page of the site in another spelling, such as `%C3%A9` for `é`. Counting settles
    that for pages known by then, and this for those found since."""
    odd = rows.filter(address__path__contains="%").order_by()
    asked = list(odd.values_list("address_id", "address__host", "address__path").distinct())
    if not asked:
        return []
    # All of them at once, as asking for each spelling takes longer than the rest of the list.
    # Bytes that aren't UTF-8 stay apart, as an older site's own addresses can be full of them.
    plain = partial(unquote, errors="surrogateescape")
    pages = {plain(key) for key in known.values_list("key", flat=True).iterator()}
    return [address_id for address_id, host, path in asked if plain(f"{host}{path}") in pages]


def _split(said: str) -> list[str]:
    """Runs of letters and digits. In many scripts a vowel is a mark on the letter before it, and
    part of the word."""
    if said.isascii():
        return re.findall(r"[a-z0-9]+", said)
    kinds = ((c, unicodedata.category(c)) for c in unicodedata.normalize("NFC", said))
    # Cf is what joins or parts letters without being seen.
    return "".join(c if c.isalnum() or k[0] == "M" else " " for c, k in kinds if k != "Cf").split()


def _said(part: str) -> list[str]:
    """Every word of part of an address, but for its ending."""
    try:
        plain = unquote(part, errors="strict")
    except UnicodeDecodeError:
        # From before addresses were UTF-8. These aren't its letters, but the same ones give the same word.
        plain = unquote(part, encoding="latin-1")
    return _split(ENDINGS.sub("", plain.casefold()))


def words(part: str) -> frozenset[str]:
    """The words of part of an address, alike whether they are one or many. Years are left out, as
    the same page is often given a new one."""
    kept = (w for w in _said(part) if w not in SMALL and w != "index" and not YEAR.fullmatch(w))
    return frozenset(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in kept)


def _numbers(words: frozenset[str]) -> frozenset[str]:
    """Those in any of the words, as `iphone14` has one too."""
    return frozenset(n for word in words for n in NUMBER.findall(word) if not YEAR.fullmatch(n))


def _parts(address: str) -> tuple[str, frozenset[str], frozenset[str]]:
    """The host of an address, the words of its last part, and all its words."""
    host, _slash, path = address.partition("/")
    parts = [part for part in path.split("?", 1)[0].split("/") if part]
    every = frozenset().union(*map(words, parts))
    # What `/gutters/index.php` and `/gutters/2024` name is the folder. One with only small words, as
    # `/what-is-it`, names something, and nothing can be said of what.
    while parts and _names_its_folder(parts[-1]):
        parts.pop()
    return host, words(parts[-1]) if parts else frozenset(), every


def _names_its_folder(part: str) -> bool:
    said = _said(part)
    return bool(said) and all(word == "index" or YEAR.fullmatch(word) for word in said)


@dataclass(frozen=True)
class Page:
    id: UUID
    address: str
    title: str


@dataclass(frozen=True)
class _Placed:
    page: Page
    host: str
    last: frozenset[str]
    every: frozenset[str]


class Closest:
    """Finds the page of a site whose address is nearest to one that isn't there."""

    def __init__(self, log: CrawlerLog):
        self._placed: list[_Placed] = []
        # Where in that list the pages are with these very words in the last part, those with them in one
        # folder, and those with each word in the last part.
        self._alike: dict[frozenset[str], list[int]] = defaultdict(list)
        self._inside: dict[tuple[frozenset[str], str], list[int]] = defaultdict(list)
        self._with: dict[str, list[int]] = defaultdict(list)
        self._both: dict[tuple[str, str], list[int]] = {}
        listed = _own_pages(log).order_by("address", "id").values_list("id", "address", "title", "h1")
        for n, (id_, address, title, h1) in enumerate(_told_apart(list(listed))):
            host, last, every = _parts(address.split("://", 1)[-1])
            page = Page(id_, address, " ".join((title or h1).split()))
            self._placed.append(_Placed(page, host, last, every))
            self._alike[last].append(n)
            for word in every - last:
                self._inside[last, word].append(n)
            for word in last:
                self._with[word].append(n)

    def to(self, address: str) -> Page | None:
        host, last, every = _parts(address)
        named = frozenset(word for word in last if not word.isdigit())
        if not named:
            # A number alone says nothing: /page/2, or a day in an archive.
            return None
        best, found = None, None
        for n in self._near(last, every):
            placed = self._placed[n]
            close = 2 * len(last & placed.last) / (len(last) + len(placed.last))
            # Part 2 isn't nearly part 3, and a number they share isn't enough.
            if close < CLOSE or not named & placed.last or _numbers(last) != _numbers(placed.last):
                continue
            page = placed.page
            order = (-close, -len(every & placed.every), placed.host != host, len(page.address), page.address)
            if best is None or order < best:
                best, found = order, page
        return found

    def _near(self, last: frozenset[str], every: frozenset[str]) -> set[int]:
        """The pages worth comparing: those that something tells from all but a few of the others."""
        ways = [self._alike.get(last, [])]
        ways += [self._inside.get((last, word), []) for word in every - last]
        have = sorted((len(self._with[word]), word) for word in last if word in self._with)
        ways += [self._with[word] for _n, word in have]
        # Words that are each in many addresses can be in few together.
        many = [word for n, word in have if n > COMMON][:3]
        ways += [self._with_both(*pair) for pair in combinations(many, 2)]
        return {n for way in ways if len(way) <= COMMON for n in way}

    def _with_both(self, one: str, other: str) -> list[int]:
        if (one, other) not in self._both:
            self._both[one, other] = list(set(self._with[one]).intersection(self._with[other]))
        return self._both[one, other]


def _told_apart(listed: list[tuple]) -> list[tuple]:
    """Without pages that only what is after the `?` tells from another, as nothing here says which was
    meant. The one with nothing after it stays."""
    by_path: dict[str, list[tuple]] = defaultdict(list)
    for row in listed:
        by_path[row[1].split("?", 1)[0]].append(row)
    kept = []
    for path, rows in by_path.items():
        plain = [row for row in rows if row[1] == path]
        kept += plain or (rows if len(rows) == 1 else [])
    return kept
