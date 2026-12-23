"""The states, regions and cities a sentence names (decision 0043).

ChatGPT's website answers as if the reader were somewhere in particular, so a
question that names no place can get "In Melbourne, ...". `named` finds such
places, so the fact step can tell a guess from something the keyword asked.

The names are a fixed list, `data/areas.json`, not a model: the same sentence
always gives the same places, and a missing one is a one-line fix.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

# A name that is also an everyday word is a place only after one of these.
_PLACED = r"(?:in|near|around|across|outside|throughout)\s+(?:the\s+)?"


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads((Path(__file__).parent / "data" / "areas.json").read_text("utf-8"))


@lru_cache(maxsize=32)
def _names(country: str) -> tuple[re.Pattern[str] | None, dict[str, frozenset[int]]]:
    """A pattern for every name in a country, and the areas each belongs to."""
    of: dict[str, set[int]] = {}
    for i, area in enumerate(_data()["areas"].get(country, [])):
        for name in area:
            of.setdefault(name.lower(), set()).add(i)
    if not of:
        return None, {}
    # The longest first, so "West Virginia" is not read as Virginia.
    names = "|".join(re.escape(n) for n in sorted(of, key=lambda n: (-len(n), n)))
    return re.compile(rf"(?<![\w-])(?:{names})(?![\w-])", re.I), {n: frozenset(a) for n, a in of.items()}


@lru_cache(maxsize=1)
def _everyday() -> frozenset[str]:
    return frozenset(w.lower() for w in _data()["words"])


def named(text: str, country: str, *, typed: bool = False) -> frozenset[frozenset[int]]:
    """The places `text` names, each as the areas it could be in.

    A keyword is `typed`: it may be in lower case, and every name in it counts.
    In an answer a name needs its capital, and one that is also an everyday
    word ("Reading", "Orange") must follow a word such as "in".
    """
    pattern, of = _names(country)
    if pattern is None:
        return frozenset()
    found = set()
    for m in pattern.finditer(text):
        name = m.group(0)
        if not typed:
            if not name[0].isupper():
                continue
            if name.lower() in _everyday() and not re.search(_PLACED + r"\Z", text[: m.start()], re.I):
                continue
        found.add(of[name.lower()])
    return frozenset(found)
