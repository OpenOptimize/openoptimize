"""What a link to a site shows: chosen when it is made, and kept with it. See docs/decisions/0232."""

from __future__ import annotations

import codecs
import re
import sys
import unicodedata
from array import array
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from uuid import UUID

from django.db.models import Count, Max, Sum
from ninja import Field, Schema
from pydantic import ValidationError

from accounts.models import Workspace
from googledata import performance, query, sitepages
from googledata.models import SearchAddress, Source
from googledata.properties import of_site
from googledata.sitepages_api import Compare, Range

Measure = Literal["clicks", "impressions", "ctr", "position"]
ONLY_MOST = 10


class Only(Schema):
    """Leave out every figure that isn't for these queries or pages."""

    on: Literal["query", "page"]
    operator: Literal["contains", "not_contains"]
    value: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")


class About(Schema):
    """Which of Google's figures, for a link or a report."""

    measures: list[Measure] = Field(min_length=1, max_length=4)
    type: Source = Source.WEB
    range: Range = "28"
    compare: Compare = "previous"
    country: str = Field("", pattern=r"^[a-z]{0,3}$")
    device: Literal["", "desktop", "mobile", "tablet"] = ""
    only: list[Only] = Field([], max_length=ONLY_MOST)
    # The small "Made with OpenOptimize" at the foot.
    mark: bool = True


class Shows(About):
    # Of `screens.SCREENS`, in the order they are shown.
    screens: list[str] = Field(min_length=1, max_length=50)
    # Whether whoever opens it can look at other dates. All of them, then.
    choose_dates: bool = False


@dataclass(frozen=True)
class View:
    """What there is to show, worked out for one request."""

    workspace: Workspace
    site_id: UUID
    shows: Shows
    measures: list[str]
    dates: sitepages.Dates | None = None
    asked: performance.Asked | None = None
    # Days without any figures, among those a visitor may choose from.
    empty: list[date] = field(default_factory=list)

    def numbers(self, found: dict | None) -> dict[str, Any] | None:
        """Only the figures chosen. The rest never leave the server."""
        return None if found is None else {m: found[m] for m in self.measures}


def view(workspace: Workspace, site_id, shows: Shows, range_: str = "", compare: str = "") -> View:
    """`range_` and `compare` are what the visitor asked for, which counts only where the link lets
    them choose. A link for dates there are no figures for shows none: never other dates."""
    range_ = (shows.choose_dates and range_) or shows.range
    compare = (shows.choose_dates and compare) or shows.compare
    source = shows.type
    placed = performance.places(source)
    measures = [m for m in query.METRICS if m in shows.measures and (placed or m != "position")]
    nothing = View(workspace, site_id, shows, measures)
    stand = sitepages.standing(workspace, site_id)
    if stand.first is None or stand.last is None:
        return nothing
    first = min(performance.first_day(workspace, site_id, source, stand.first), stand.last)
    dates = sitepages.dates(first, stand.last, range_, compare)
    periods = dates.periods
    given = sitepages.given_days(range_, first, stand.last)
    if not shows.choose_dates:
        if range_ == "all":
            periods = [(first, stand.last), *periods[1:]] if dates.range == "all" else [(first, stand.last)]
        elif given is None and dates.range != range_:
            return nothing
        beside = sitepages.given_days(compare, first, stand.last)
        if beside is None and dates.compare != compare:
            periods = periods[:1]
    device = shows.device if "devices" in performance.lists(source) else ""
    asked = performance.Asked(
        source,
        periods,
        country=shows.country,
        device=device,
        # The days after the last final one follow a range that moves on, never two days someone chose.
        to_the_last=given is None and periods[0][1] == dates.last,
        only=tuple(filters(workspace, site_id, shows.only)),
    )
    empty = performance.empty_days(workspace, site_id, source, first, stand.last)
    return View(workspace, site_id, shows, measures, dates, asked, empty)


def filters(workspace: Workspace, site_id, only: list[Only]) -> list[query.Filter]:
    """What is left out must not get through because it was typed another way than Google gives it."""
    urls = [typed(part) for part in only if part.on == "page"]
    also = _written_otherwise(workspace, site_id, urls) if urls else {}
    found = []
    for part in only:
        text = part.value.strip()
        if part.on == "page":
            text = typed(part)
            found.append(query.Filter(part.on, part.operator, [text], also[text]))
        else:
            # An accent can be part of its letter or follow it.
            forms = [text, *(unicodedata.normalize(form, text) for form in ("NFC", "NFD"))]
            found.append(query.Filter(part.on, part.operator, list(dict.fromkeys(forms))))
    return found


# Anything but plain letters and signs, and what stands for one: `%C3%A9`, or `+` for a space.
CODED = r"[%+]|[^ -~]"
# What was found lately, as every request of a visitor asks the same. By the addresses there were.
_found: OrderedDict[tuple, array[int]] = OrderedDict()
_FOUND_MOST = 64


def _written_otherwise(workspace: Workspace, site_id, texts: list[str]) -> dict[str, array[int]]:
    """The site's addresses with each text in them that the database can't see is there. One with
    nothing in code reads as it is written, so it finds those."""
    ids = sorted(p.id for p in of_site(workspace, site_id))
    held = SearchAddress.objects.in_workspace(workspace).filter(property__in=ids)
    # An address never changes. A lower number can come in after a higher one, so the last isn't enough.
    now = held.aggregate(n=Count("id"), last=Max("id"), all=Sum("id"))
    keys = {text: (workspace.pk, *ids, *now.values(), text) for text in texts}
    also = {text: _found[key] for text, key in keys.items() if key in _found}
    new = [text for text in keys if text not in also]
    if new:
        also |= {text: array("q") for text in new}
        for id_, address in held.filter(address__regex=CODED).values_list("id", "address").iterator():
            read, plain = reads(address), address.encode().lower()
            for text in new:
                if text in read and text.encode() not in plain:
                    also[text].append(id_)
        for text in new:
            _found[keys[text]] = also[text]
        while len(_found) > _FOUND_MOST:
            _found.popitem(last=False)
    return also


def typed(part: Only) -> str:
    """What a filter by URL looks for. Were nothing left of it, everything would have it."""
    text = part.value.strip()
    return reads(text) or text


def reads(text: str) -> str:
    """An address, or a part of one, as a person reads it, so that every way to write it is one."""
    while True:
        # A code can itself be in code, any number of times.
        plain = _CODES.sub(_letters, _PERCENTS.sub("%", text))
        if plain == text:
            break
        text = plain
    if text.isascii():
        return _SPACES.sub(" ", text.replace("\0", "").lower())
    # Those that can't be seen, and the other spaces, letters and signs that look the same.
    text = unicodedata.normalize("NFKC", text.translate(_UNSEEN)).casefold()
    return _SPACES.sub(" ", unicodedata.normalize("NFKC", text))


_SPACES = re.compile(r"[+\s]")
_UNSEEN = dict.fromkeys([0, *(n for n in range(sys.maxunicode + 1) if unicodedata.category(chr(n)) == "Cf")])
_PERCENTS = re.compile(r"%(?:25)+")
_CODES = re.compile(r"(?:%[0-9A-Fa-f]{2})+")


def _letters(codes: re.Match[str]) -> str:
    return bytes.fromhex(codes[0].replace("%", "")).decode(errors="oldletters")


def _old(error: UnicodeError) -> tuple[str, int]:
    """From before addresses were all in UTF-8. Only the letters that aren't."""
    assert isinstance(error, UnicodeDecodeError)
    return error.object[error.start : error.end].decode("latin-1"), error.end


codecs.register_error("oldletters", _old)


class OnlyOut(Schema):
    on: str
    operator: str
    value: str


def told(only: list[Only]) -> list[dict]:
    """The filters, for whoever has a link. What is left out is said to be, without naming it: that is
    often why it was left out."""
    said = [part.dict() | ({"value": ""} if part.operator == "not_contains" else {}) for part in only]
    return [part for n, part in enumerate(said) if part not in said[:n]]


def kept(stored: Any) -> Shows | None:
    """What a link shows, as it was stored. None when this version can't read it: it shows nothing."""
    try:
        return Shows.model_validate(stored)
    except ValidationError:
        return None
