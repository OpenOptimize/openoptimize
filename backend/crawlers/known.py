"""The crawlers this app can name, and telling which one a request says it is.

They are data, in `data/known.json`, so one can be added without touching any code. Which kind a
crawler is follows what its maker says it is for (docs/decisions/0186).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path

FILE = Path(__file__).parent / "data" / "known.json"
# For a crawler that says it is one and isn't in the list.
OTHER = "other"


class Kind(StrEnum):
    SEARCH = "search"
    AI_ANSWERS = "ai-answers"
    AI_TRAINING = "ai-training"
    SEO = "seo"
    PREVIEW = "preview"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Crawler:
    id: str
    name: str
    maker: str
    kind: Kind
    # What its user agent has in it, in any case. The first crawler in the file that matches wins.
    match: tuple[str, ...]
    # Where its maker describes it.
    about: str


@cache
def everyone() -> dict[str, Crawler]:
    rows = json.loads(FILE.read_text("utf-8"))["crawlers"]
    found = [
        Crawler(r["id"], r["name"], r["maker"], Kind(r["kind"]), tuple(r["match"]), r["about"]) for r in rows
    ]
    found.append(Crawler(OTHER, "Other crawlers", "", Kind.OTHER, (), ""))
    return {crawler.id: crawler for crawler in found}


# A name on its own, not the end of a longer one: "adbot" is not in "RoadBot".
_EDGE = r"(?<![a-z0-9])"


@cache
def _named() -> re.Pattern:
    """One search for them all: most requests are from people, so it has to be quick to say no."""
    tokens = sorted({t.lower() for c in everyone().values() for t in c.match}, key=lambda t: -len(t))
    return re.compile(_EDGE + "(?:" + "|".join(map(re.escape, tokens)) + ")")


@cache
def _order() -> dict[str, tuple[int, str]]:
    found: dict[str, tuple[int, str]] = {}
    for place, crawler in enumerate(everyone().values()):
        for token in crawler.match:
            found.setdefault(token.lower(), (place, crawler.id))
    return found


# A crawler that isn't in the list usually says so itself. Some phones have "bot" in their name.
_SAYS_SO = re.compile(r"(?:bot|crawler|spider)(?![a-z])")
_PHONES = re.compile(r"(?<![a-z0-9])cubot(?![a-z0-9])")


def recognize(agent: str) -> str | None:
    """The id of the crawler this user agent names, or None for anything that may be a person."""
    said = agent.lower()
    names = [_order()[m] for m in _named().findall(said)]
    if names:
        return min(names)[1]
    return OTHER if _SAYS_SO.search(_PHONES.sub("", said)) else None
