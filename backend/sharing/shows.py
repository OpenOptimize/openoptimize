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
from typing import Any, Literal, NamedTuple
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
    urls = [part for part in only if part.on == "page"]
    coded = _coded(workspace, site_id, urls) if urls else {}
    found = []
    for part in only:
        if part.on == "page":
            key = _Key.of(part)
            also, never = coded[key]
            # Only an address in code can have other letters, and all of those are in `also`.
            found.append(query.Filter(part.on, part.operator, [key.text] if key.plain else [], also, never))
        else:
            text = _given(part)
            # An accent can be part of its letter or follow it.
            forms = [text, *(unicodedata.normalize(form, text) for form in ("NFC", "NFD"))]
            found.append(query.Filter(part.on, part.operator, list(dict.fromkeys(forms))))
    return found


class _Key(NamedTuple):
    """All of a filter by URL that says which addresses have its text."""

    text: str
    # What to look for in the address as it is written, for what is to be left out: then it is, when in doubt.
    raw: str | None

    @classmethod
    def of(cls, part: Only) -> _Key:
        return cls(typed(part), _given(part) if part.operator == "not_contains" else None)

    @property
    def plain(self) -> bool:
        """Whether the database can look for the text itself."""
        return self.text.isascii() and self.text.isprintable()

    def has(self, address: str, read: str) -> bool:
        """`read` is the address as `reads` gives it."""
        if self.text in read:
            return True
        return self.raw is not None and (self.text in _squeezed(read) or _seen(self.raw, address))


def has(part: Only, address: str) -> bool:
    """Whether an address has what a filter looks for, whichever way it is written."""
    return _Key.of(part).has(address, reads(address))


def _seen(text: str, address: str) -> bool:
    """Whether the text is in the address as it is written. The database sees at least this."""
    return _lowered(text) in _lowered(address)


def _lowered(text: str) -> bytes:
    """Only the plain letters, which are the same everywhere."""
    return text.encode(errors="surrogatepass").lower()


def _given(part: Only) -> str:
    return part.value.strip() or part.value


# Anything but plain letters and signs, and what stands for one: `%C3%A9`, `+` for a space, and `xn--` for
# a host with others in it.
CODED = r"[%+]|[^!-~]|[xX][nN]--"
# What was found lately, as every request of a visitor asks the same. By the addresses there were.
_Coded = tuple[array, array]
_found: OrderedDict[tuple, _Coded] = OrderedDict()
_FOUND_MOST = 64


def _coded(workspace: Workspace, site_id, parts: list[Only]) -> dict[_Key, _Coded]:
    """The site's addresses with something in code that have each text where the database can't see it,
    and those where what it may see isn't there: `20` in `%20`. The rest read as they are written."""
    ids = sorted(p.id for p in of_site(workspace, site_id))
    held = SearchAddress.objects.in_workspace(workspace).filter(property__in=ids)
    # An address never changes. A lower number can come in after a higher one, so the last isn't enough.
    now = held.aggregate(n=Count("id"), last=Max("id"), all=Sum("id"))
    keys = {key: (workspace.pk, *ids, *now.values(), key) for key in map(_Key.of, parts)}
    said = {key: kept for key, at in keys.items() if (kept := _found.get(at)) is not None}
    new = {key: (array("q"), array("q")) for key in keys if key not in said}
    if new:
        for id_, address in held.filter(address__regex=CODED).values_list("id", "address").iterator():
            read = reads(address)
            for key, (also, never) in new.items():
                if key.has(address, read):
                    if not (key.plain and _seen(key.text, address)):
                        also.append(id_)
                elif key.text.upper() in address.upper():
                    # Some other letters have a plain one as their capital.
                    never.append(id_)
        for key, kept in new.items():
            _found[keys[key]] = kept
        while len(_found) > _FOUND_MOST:
            _found.popitem(last=False)
    return said | new


def typed(part: Only) -> str:
    """What a filter by URL looks for. Were nothing left of it, everything would have it."""
    text = _given(part)
    read = reads(text)
    return (_squeezed(read) if part.operator == "not_contains" else read) or text


def reads(text: str) -> str:
    """An address, or a part of one, as a person reads it, so that every way to write it is one."""
    text = _HOSTS.sub(_host, text)
    while True:
        # A code can itself be in code, any number of times, or in signs that look like one.
        plain = _CODES.sub(_letters, _WIDE.sub(_wide, _PERCENTS.sub("%", text)))
        if plain.isascii():
            plain = plain.translate(_UNSEEN).lower()
        else:
            # The letters and signs that look the same are one. A capital dotted I leaves its dot.
            plain = unicodedata.normalize("NFKC", plain.translate(_UNSEEN)).casefold()
            plain = unicodedata.normalize("NFKC", plain).replace("i\u0307", "i")
        if plain == text or "%" not in plain:
            return _SPACES.sub(" ", plain)
        text = plain


def _squeezed(read: str) -> str:
    return re.sub(" +", " ", read)


_SPACES = re.compile(r"[+\s]")
# Not to be seen: what only says how to show the letter beside it, blanks that aren't spaces, and the rest
# of the controls.
_UNSEEN = dict.fromkeys(
    n
    for n in range(sys.maxunicode + 1)
    if unicodedata.category(chr(n)) == "Cf"
    or (unicodedata.category(chr(n)) == "Cc" and chr(n) not in "\t\n\v\f\r\x85")
    or n in (0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0, *range(0x180B, 0x1810), *range(0xFE00, 0xFE10))
    or 0xE0100 <= n < 0xE01F0
)
_PERCENTS = re.compile(r"%(?:25)+")
_CODES = re.compile(r"(?:%[0-9A-Fa-f]{2})+")


def _letters(codes: re.Match[str]) -> str:
    return bytes.fromhex(codes[0].replace("%", "")).decode(errors="oldletters")


# A way browsers once had, which Google still lists.
_WIDE = re.compile(r"(?:%[uU][0-9A-Fa-f]{4})+")


def _wide(codes: re.Match[str]) -> str:
    return bytes.fromhex(re.sub("%[uU]", "", codes[0])).decode("utf-16-be", "replace")


_HOSTS = re.compile(r"\bxn--([a-z0-9-]+)", re.IGNORECASE | re.ASCII)


def _host(label: re.Match[str]) -> str:
    try:
        name = label[1].encode().decode("punycode")
        name.encode()
    except (UnicodeError, ValueError, OverflowError):
        # Only a part of one, or not one.
        return label[0]
    return name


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
